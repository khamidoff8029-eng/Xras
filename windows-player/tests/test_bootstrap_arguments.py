"""GUI argument failures preserve argparse exit codes without a console."""
import io
from pathlib import Path
import unittest
from unittest.mock import patch

from bootstrap import main


class BootstrapArgumentsTests(unittest.TestCase):
    def test_missing_self_test_output_in_windowed_mode_shows_usage_and_exits_2(self):
        with patch('sys.stdout', None), patch('sys.stderr', None), \
                patch('tkinter.messagebox.showinfo') as dialog, \
                patch('player.main') as player, patch('frozen_smoke.run') as smoke:
            with self.assertRaises(SystemExit) as caught:
                main(['--self-test'])
            self.assertEqual(caught.exception.code, 2)
            self.assertIn('OUTPUT_JSON', ''.join(str(call) for call in dialog.call_args_list))
            smoke.assert_not_called()
            player.assert_not_called()

    def test_missing_desktop_does_not_mask_argument_error(self):
        with patch('sys.stdout', None), patch('sys.stderr', None), \
                patch('tkinter.messagebox.showinfo', side_effect=RuntimeError('no desktop')):
            with self.assertRaises(SystemExit) as caught:
                main(['--self-test'])
            self.assertEqual(caught.exception.code, 2)

    def test_explicit_output_dispatches_only_offline_smoke_and_preserves_result(self):
        output = Path('xras-package8-command-test') / 'smoke.json'
        with patch('frozen_smoke.run', return_value=1) as smoke, patch('player.main') as player:
            self.assertEqual(main(['--self-test', str(output)]), 1)
            smoke.assert_called_once_with(output)
            player.assert_not_called()

    def test_console_error_still_uses_stderr(self):
        stream = io.StringIO()
        with patch('sys.stderr', stream), patch('tkinter.messagebox.showinfo') as dialog:
            with self.assertRaises(SystemExit) as caught:
                main(['--self-test'])
            self.assertEqual(caught.exception.code, 2)
            self.assertIn('expected one argument', stream.getvalue())
            dialog.assert_not_called()

    def test_help_without_console_is_safe(self):
        with patch('sys.stdout', None), patch('sys.stderr', None), \
                patch('tkinter.messagebox.showinfo') as dialog:
            with self.assertRaises(SystemExit) as caught:
                main(['--help'])
            self.assertEqual(caught.exception.code, 0)
            dialog.assert_called_once()

    def test_frozen_windowed_build_does_not_trust_dummy_streams(self):
        stream = io.StringIO()
        with patch('sys.frozen', True, create=True), patch('sys.stderr', stream), \
                patch('tkinter.messagebox.showinfo') as dialog:
            with self.assertRaises(SystemExit) as caught:
                main(['--self-test'])
            self.assertEqual(caught.exception.code, 2)
            self.assertEqual(stream.getvalue(), '')
            self.assertTrue(dialog.called)
