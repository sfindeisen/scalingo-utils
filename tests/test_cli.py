import contextlib
import io
import unittest

from scalingo_utils import __version__
from scalingo_utils.cli import main


class VersionTest(unittest.TestCase):
    def test_prints_version(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as exit_:
            main(["--version"])
        self.assertEqual(exit_.exception.code, 0)
        self.assertEqual(out.getvalue(), f"scalingo-utils {__version__}\n")


if __name__ == "__main__":
    unittest.main()
