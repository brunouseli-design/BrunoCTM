import json, tempfile, unittest
from datetime import date
from pathlib import Path
import config_progetto as CFG
import collection_runtime as C
import runtime_bootstrap as B


class TestMatrice(unittest.TestCase):
    def test_raccolta_legge_la_matrice(self):
        self.assertEqual(C.LAST, date.fromisoformat(CFG.C['periodo']['ultimo_giorno_servizio']))
        self.assertEqual(B.LAST, C.LAST); self.assertEqual(B.FIRST, C.FIRST)
        self.assertEqual(C.DEADLINE, B.COLLECTION_END)

    def test_variazione_si_propaga(self):
        d = json.loads(Path('config/progetto.json').read_text()); d['periodo']['ultimo_giorno_servizio'] = '2027-03-02'
        p = Path(tempfile.mkdtemp()) / 'progetto.json'; p.write_text(json.dumps(d))
        self.assertEqual(CFG.carica([p])['periodo']['ultimo_giorno_servizio'], '2027-03-02')

    def test_matrice_mancante_respinta(self):
        with self.assertRaises(FileNotFoundError):
            CFG.carica([Path('/non/esiste.json')])


if __name__ == '__main__':
    unittest.main()
