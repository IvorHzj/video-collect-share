import os
import tempfile
import unittest
from pathlib import Path
import bootstrap


class BootstrapTests(unittest.TestCase):
    def test_incomplete_environment_is_preserved_and_rebuilt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);broken=root/'.venv';broken.mkdir()
            (broken/'keep.txt').write_text('previous incomplete installation')
            env,exe=bootstrap.ensure_environment(root)
            self.assertTrue(bootstrap.environment_ready(exe))
            self.assertEqual(env,root/'.venv')
            backups=list((root/'runtime').glob('incomplete-env-*/keep.txt'))
            self.assertEqual(len(backups),1)
            self.assertEqual(backups[0].read_text(),'previous incomplete installation')
            if os.name!='nt':self.assertTrue(exe.is_symlink())

    def test_external_environment_symlink_is_not_reused(self):
        if os.name=='nt':self.skipTest('Symbolic-link permission varies on Windows')
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);outside=root/'external';outside.mkdir()
            (root/'.venv').symlink_to(outside,target_is_directory=True)
            with self.assertRaises(RuntimeError):bootstrap.ensure_environment(root)
            self.assertEqual(list(outside.iterdir()),[])


if __name__=='__main__':unittest.main()
