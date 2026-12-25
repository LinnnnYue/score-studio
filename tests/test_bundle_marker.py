import unittest
from unittest.mock import Mock

from check_bundle import BUNDLE_NSS, BUNDLE_UNK, EXE, check_exe


def view(binary):
    return Mock(files={EXE}, read=Mock(return_value=binary))


class BundleMarkerTests(unittest.TestCase):
    def test_constant_is_shared(self):
        portable = b"MZ" + BUNDLE_NSS + BUNDLE_UNK
        installer = b"MZ" + BUNDLE_NSS + BUNDLE_NSS
        self.assertEqual(check_exe(view(portable), view(installer)), [])
        self.assertTrue(check_exe(view(installer), view(installer)))
        self.assertTrue(check_exe(view(portable), view(portable)))
        self.assertTrue(check_exe(view(portable), view(installer + b"x")))
        self.assertTrue(check_exe(view(BUNDLE_UNK * 2), view(BUNDLE_NSS * 2)))
