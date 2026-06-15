import unittest

from app import _looks_like_login_submit, _looks_like_reset_control


class ResetControlMatchingTests(unittest.TestCase):
    def test_matches_reset_related_labels(self) -> None:
        self.assertTrue(_looks_like_reset_control("Reset Timer"))
        self.assertTrue(_looks_like_reset_control("Reset timer"))
        self.assertTrue(_looks_like_reset_control("Reset"))
        self.assertTrue(_looks_like_reset_control("Reset now"))
        self.assertFalse(_looks_like_reset_control("Start session"))
        self.assertFalse(_looks_like_reset_control("Continue"))

    def test_matches_login_submit_labels(self) -> None:
        self.assertTrue(_looks_like_login_submit("ID_SignIn"))
        self.assertTrue(_looks_like_login_submit("Sign In"))
        self.assertTrue(_looks_like_login_submit("Log in"))
        self.assertTrue(_looks_like_login_submit("Continue"))
        self.assertFalse(_looks_like_login_submit("Reset Timer"))


if __name__ == "__main__":
    unittest.main()
