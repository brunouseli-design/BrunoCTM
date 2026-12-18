"""Versioned supplemental GTFS RT acquisition in the existing collector runner."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
import gzip, hashlib, io, json, logging, os, time, zipfile

STATIC_CHECK_SECONDS = 4*3600
SUPPLEMENT_RESERVE_BYTES = 2_000_000_000
STALE_SECONDS = 120

BASE_URL = "https://flashnetctm.miz.it/download/gtfs/"
FEEDS = {
    "vehicle-positions_v2": "vehicle",
    "trip-updates_v2": "trip_update",
    "service-alerts": "alert",
}
LOG = logging.getLogger("ctm.archive.v2")

def utc():
    return datetime.now(timezone.utc).isoformat()

def read(p):
    try:
        return json.loads(p.read_bytes())
    except (OSError, ValueError):
        return None

def atomic_new(m, p, data):
    # Existing service-day writer owns the only runner lock; don't replace any originals.
    if p.exists():
        if p.read_bytes() != data:
            raise FileExistsError("Conflicting capture path; refusing overwrite")
    else:
        m.atomic(p, data)

def capture(m, slot, kind):
    timestamp = datetime.fromtimestamp(slot, timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    stem = m.BASE / "snapshots" / timestamp[:8] / "v2" / (timestamp + "-" + kind)
    metadata = stem.with_suffix(".json")
    payload = stem.with_suffix(".pb.gz")
    stream = m.BASE / "v2-archive"
    if metadata.exists():
        return read(metadata)
    url = BASE_URL + "gtfs-rt-" + kind + ".pb"
    record = dict(kind=kind, url=url, archive_lineage="flashnet-v2",
                  scheduled_at=slot, requested_at=utc(), target_interval_seconds=m.POLL_SECONDS,
                  service_date=m.DAY.isoformat(), valid_gtfs_rt=False)
    try:
        if payload.exists():  # interrupted after write, before metadata; no overwriting
            raise FileExistsError("Uncommitted original exists")
        raw, response = m.request(url, 20 * 1024 * 1024)
        record.update(response)
        feed = m.pb.FeedMessage.FromString(raw)
        if not feed.IsInitialized() or feed.header.gtfs_realtime_version not in {"1.0", "2.0"}:
            raise ValueError("Invalid archive GTFS-RT")
        if any(not e.is_deleted and not e.HasField(FEEDS[kind]) for e in feed.entity):
            raise ValueError("Unexpected entity type")
        raw_sha = hashlib.sha256(raw).hexdigest()
        if response.get("sha256") != raw_sha:
            raise ValueError("Raw checksum mismatch")
        data = gzip.compress(raw, mtime=0)
        atomic_new(m, payload, data)
        stamp = feed.header.timestamp if feed.header.HasField("timestamp") and feed.header.timestamp > 0 else None
        age = round(time.time() - stamp, 3) if stamp is not None else None
        fresh = "missing" if age is None else "future" if age < 0 else "stale" if age > STALE_SECONDS else "fresh"
        record.update(valid_gtfs_rt=True, version=feed.header.gtfs_realtime_version,
                      timestamp=stamp, header_age_seconds=age, header_state=fresh,
                      incrementality=feed.header.incrementality, entities=len(feed.entity),
                      payload=payload.relative_to(m.BASE).as_posix(), gzip_sha256=hashlib.sha256(data).hexdigest())
    except Exception as exc:
        record["error_type"] = type(exc).__name__
        LOG.warning("CTM_V2_ARCHIVE_ERROR type=%s feed=%s day=%s", type(exc).__name__, kind, m.DAY)
    record["completed_at"] = utc()
    atomic_new(m, metadata, json.dumps(record, indent=2).encode())
    if record["valid_gtfs_rt"]:
        latest = stream / (kind + "-last.json")
        if not latest.exists():
            LOG.info("CTM_V2_ARCHIVE_FIRST feed=%s day=%s utc=%s bytes=%s sha256=%s gzip_sha256=%s header_state=%s header_age_seconds=%s",
                     kind, m.DAY, record["completed_at"], record["bytes"], record["sha256"], record["gzip_sha256"],
                     record["header_state"], record["header_age_seconds"])
        out = {**record, "metadata": metadata.relative_to(m.BASE).as_posix()}
        m.save_json(latest, out)
        last_fresh = stream / (kind + "-last-fresh.json")
        if record["header_state"] == "fresh":
            if not last_fresh.exists():
                LOG.info("CTM_V2_ARCHIVE_FIRST_FRESH feed=%s day=%s utc=%s bytes=%s sha256=%s header_age_seconds=%s",
                         kind, m.DAY, record["completed_at"], record["bytes"], record["sha256"], record["header_age_seconds"])
            m.save_json(last_fresh, out)
    return record

def static(m):
    """Check same-day official static independently, retaining the frozen file byte-for-byte."""
    outdir = m.BASE / "v2-archive"
    receipt = outdir / "static.json"
    attempt = outdir / "static-attempt.json"
    prior = read(attempt)
    if prior and time.time() - prior.get("time", 0) < STATIC_CHECK_SECONDS:
        return None
    m.save_json(attempt, {"time": time.time()})
    raw, meta = m.request(m.STATIC, 80*1024*1024)
    sha = hashlib.sha256(raw).hexdigest()
    if meta.get("sha256") != sha:
        raise ValueError("Static checksum mismatch")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        names = set(z.namelist())
        if not {"agency.txt", "routes.txt", "trips.txt", "stops.txt", "stop_times.txt"} <= names or not {"calendar.txt", "calendar_dates.txt"} & names:
            raise ValueError("Not a GTFS static edition")
    frozen = m.BASE / "static.zip"
    same = frozen.is_file() and hashlib.sha256(frozen.read_bytes()).hexdigest() == sha
    stored = frozen if same else m.BASE / ("static-v2-" + sha + ".zip")
    if not same:
        atomic_new(m, stored, raw)
    record = dict(meta, url=m.STATIC, service_date=m.DAY.isoformat(), retrieved_at=utc(),
                  archive_lineage="flashnet-static", sha256=sha, payload=stored.relative_to(m.BASE).as_posix(),
                  same_as_frozen=same)
    version_receipt = outdir / ("static-" + sha + ".json")
    if not version_receipt.exists():
        atomic_new(m, version_receipt, json.dumps(record, indent=2).encode())
        LOG.info("CTM_V2_ARCHIVE_STATIC day=%s utc=%s bytes=%s sha256=%s", m.DAY, record["retrieved_at"], record["bytes"], sha)
    m.save_json(receipt, record)
    return record

class Archive:
    """One bounded secondary pool inside the already locked service-day process."""
    def __init__(self, m):
        self.m = m
        self.pool = None
        self.work = {}
        self.last_capacity_log = None
    def submit(self, slot, same_civil_day):
        disk = os.statvfs(self.m.BASE)
        available = disk.f_bavail * disk.f_frsize
        if available < SUPPLEMENT_RESERVE_BYTES:
            if self.last_capacity_log is None or slot - self.last_capacity_log >= 900:
                LOG.error("CTM_V2_ARCHIVE_CAPACITY day=%s free_bytes=%s", self.m.DAY, available)
                self.last_capacity_log = slot
            return  # preserve legacy and its independent critical free-space guard
        if self.pool is None:
            self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="ctm-supplement")
        for kind, task in self.work.copy().items():
            if task.done():
                try: task.result()
                except Exception as exc: LOG.warning("CTM_V2_ARCHIVE_WORKER_ERROR feed=%s type=%s", kind,type(exc).__name__)
                self.work.pop(kind)
        for kind in FEEDS:
            if kind not in self.work:
                self.work[kind] = self.pool.submit(capture, self.m, slot, kind)
        if same_civil_day and "static" not in self.work:
            attempt = read(self.m.BASE / "v2-archive" / "static-attempt.json")
            if not attempt or time.time() - attempt.get("time", 0) >= STATIC_CHECK_SECONDS:
                self.work["static"] = self.pool.submit(static, self.m)
    def close(self):
        if self.pool is not None:
            self.pool.shutdown(wait=True, cancel_futures=False)
            for task in self.work.values():
                try: task.result()
                except Exception as exc: LOG.warning("CTM_V2_ARCHIVE_CLOSE_ERROR type=%s", type(exc).__name__)
            self.work.clear()
            self.pool = None

def latest(m_root, civil_day):
    """Metadata only, bounded dates and fixed output fields; HTTP caller must already be authorized."""
    from datetime import timedelta
    fields=("url","service_date","archive_lineage","payload","metadata","sha256","gzip_sha256","bytes",
            "entities","timestamp","requested_at","completed_at","retrieved_at","same_as_frozen","valid_gtfs_rt",
            "header_state","header_age_seconds")
    files = ("static.json",) + tuple(kind+ending for kind in FEEDS for ending in ("-last.json","-last-fresh.json"))
    days = {}
    for d in (civil_day, civil_day-timedelta(days=1)):
        directory = Path(m_root) / d.isoformat() / "v2-archive"
        rows = {}
        for file in files:
            meta = read(directory/file)
            if isinstance(meta,dict):
                rows[file] = {k:meta[k] for k in fields if k in meta}
        days[d.isoformat()] = rows
    return {"schema": "ctm-v2-archive-provenance/v1", "checked_at": utc(), "days": days}
