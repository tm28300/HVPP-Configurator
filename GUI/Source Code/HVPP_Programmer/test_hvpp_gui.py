import ast
from collections import deque
import json
from pathlib import Path
from string import Formatter
import threading
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

import hvpp_gui
from hvpp_gui import HVPPConfiguratorGUI, PageCountDialog
from hvpp_programmer import AtmelHighVoltageParallelProgrammer, HVPPCommand, WriteVerificationError
import i18n


BASE = Path(__file__).parent


class TranslationTests(unittest.TestCase):
    # Vérifie la langue choisie selon la locale système et la priorité des variables d'environnement.
    def test_system_language_and_environment_precedence(self):
        # Chaque cas contient : variables d'environnement, locale système simulée, langue attendue.
        cases = [
            # Sans variable d'environnement, une locale française sélectionne le français.
            ({}, "fr_FR", "fr"),
            # Une locale allemande non prise en charge utilise l'anglais par défaut.
            ({}, "de_DE", "en"),
            # Sans locale détectée, l'anglais est utilisé par défaut.
            ({}, None, "en"),
            # LANG en français prime sur une locale système anglaise.
            ({"LANG": "fr_FR.UTF-8"}, "en_US", "fr"),
            # Une locale française avec un trait d'union est également reconnue.
            ({"LANG": "fr-CA"}, "en_US", "fr"),
            # LANG non prise en charge prime sur la locale système française : anglais par défaut.
            ({"LANG": "de_DE.UTF-8"}, "fr_FR", "en"),
            # LC_MESSAGES prime sur LANG et sélectionne ici l'anglais.
            ({"LANG": "fr_FR", "LC_MESSAGES": "en_US"}, "fr_FR", "en"),
            # LC_ALL prime sur LC_MESSAGES et LANG et sélectionne ici le français.
            ({"LANG": "en_US", "LC_MESSAGES": "en_US", "LC_ALL": "fr_BE"}, "en_US", "fr"),
            # LC_ALL=C.UTF-8 impose une locale neutre : l'application utilise l'anglais par défaut.
            ({"LANG": "fr_FR", "LC_ALL": "C.UTF-8"}, "fr_FR", "en"),
        ]
        for environment, system_locale, expected in cases:
            with self.subTest(environment=environment, system_locale=system_locale):
                with patch.dict("os.environ", environment, clear=True), patch(
                    "i18n.locale.getlocale", return_value=(system_locale, "UTF-8")
                ):
                    self.assertEqual(i18n._system_language(), expected)

    # Analyse les appels directs à _() dans hvpp_gui.py et hvpp_programmer.py :
    # seuls les messages littéraux sont relevés, pas les textes non marqués ou dynamiques.
    # Vérifie leur traduction, celle des descriptions de fuses et les paramètres de formatage.
    def test_catalog_covers_source_messages_and_fuse_descriptions(self):
        messages = set()
        for name in ("hvpp_gui.py", "hvpp_programmer.py"):
            tree = ast.parse((BASE / name).read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "_":
                    if node.args and isinstance(node.args[0], ast.Constant):
                        messages.add(node.args[0].value)
        definitions = json.loads((BASE / "fuse_definitions.json").read_text(encoding="utf-8"))
        for chip in definitions.values():
            for groups in chip.values():
                for group in groups:
                    messages.add(group["label"])
                    messages.update(group["values"].values())
        self.assertFalse(messages - i18n.FRENCH.keys())
        for message in messages:
            with self.subTest(message=message):
                fields = lambda text: sorted(
                    (name, spec, conversion)
                    for _, name, spec, conversion in Formatter().parse(text)
                    if name is not None
                )
                self.assertEqual(fields(message), fields(i18n.FRENCH[message]))

    # Vérifie les erreurs HEX traduites et la conservation des noms de fichiers contenant des accolades.
    def test_localized_parser_errors_and_protocol_responses(self):
        programmer = AtmelHighVoltageParallelProgrammer.__new__(AtmelHighVoltageParallelProgrammer)
        with patch.object(i18n, "LANGUAGE", "fr"):
            with patch.object(programmer, "_parse_intel_hex", return_value={}):
                self.assertEqual(
                    programmer._verify_memory("empty.hex", 32, 64, 1, "Flash"),
                    "1 Le fichier HEX ne contient aucune donnée",
                )
            with patch("builtins.open", unittest.mock.mock_open(read_data="invalid\n")):
                with self.assertRaisesRegex(ValueError, "Ligne HEX 1 invalide"):
                    programmer._parse_intel_hex("invalid.hex")
            text = i18n._("{memory} memory successfully written from:\n{filename}",
                          memory="Flash", filename="/tmp/{firmware}.hex")
            self.assertIn("/tmp/{firmware}.hex", text)
            self.assertTrue(text.startswith("Mémoire Flash"))


class ProgrammerSequenceTests(unittest.TestCase):
    def setUp(self):
        self.language_patch = patch.object(i18n, "LANGUAGE", "en")
        self.language_patch.start()
        self.addCleanup(self.language_patch.stop)
        self.programmer = AtmelHighVoltageParallelProgrammer.__new__(AtmelHighVoltageParallelProgrammer)
        self.operations = Mock()
        for name in ("erase", "write_flash", "verify_flash", "write_eeprom", "verify_eeprom"):
            getattr(self.operations, name).return_value = "0"
        self.programmer._send_command = self.operations.erase
        self.programmer._write_flash_memory = self.operations.write_flash
        self.programmer._verify_flash_memory = self.operations.verify_flash
        self.programmer._write_eeprom_memory = self.operations.write_eeprom
        self.programmer._verify_eeprom_memory = self.operations.verify_eeprom
        self.programmer._handle_operation_stop = Mock(side_effect=RuntimeError("Operation stopped"))
        self.stop_event = threading.Event()
        self.progress = Mock()

    def execute(self, command, memory="flash"):
        return self.programmer.programmer_communicate(
            command, f"{memory}:firmware.hex", self.progress, self.stop_event
        )

    def steps(self):
        return [entry[0] for entry in self.operations.mock_calls]

    # Vérifie les étapes, leur ordre et leurs arguments pour chaque commande Flash ou EEPROM.
    def test_explicit_commands_run_only_their_own_steps(self):
        cases = [
            (HVPPCommand.WRITE_MEMORY, "flash", ["write_flash"]),
            (HVPPCommand.VERIFY_MEMORY, "flash", ["verify_flash"]),
            (HVPPCommand.WRITE_VERIFY_MEMORY, "flash", ["write_flash", "verify_flash"]),
            (HVPPCommand.ERASE_WRITE_MEMORY, "flash", ["erase", "write_flash"]),
            (HVPPCommand.ERASE_WRITE_VERIFY_MEMORY, "flash", ["erase", "write_flash", "verify_flash"]),
            (HVPPCommand.WRITE_VERIFY_MEMORY, "eeprom", ["write_eeprom", "verify_eeprom"]),
        ]
        for command, memory, expected in cases:
            with self.subTest(command=command, memory=memory):
                self.operations.reset_mock()
                self.assertEqual(self.execute(command, memory), "0")
                self.assertEqual(self.steps(), expected)
                for step in expected:
                    if step == "erase":
                        self.operations.erase.assert_called_once_with("07", "", 0)
                    else:
                        getattr(self.operations, step).assert_called_once_with(
                            "firmware.hex", self.progress, self.stop_event
                        )

    # Vérifie qu'un effacement échoué interrompt les deux commandes composites et signale l'erreur.
    def test_erase_failure_stops_both_erase_commands(self):
        for command in (HVPPCommand.ERASE_WRITE_MEMORY, HVPPCommand.ERASE_WRITE_VERIFY_MEMORY):
            for language, expected in (("en", "Failed to erase chip"), ("fr", "Échec de l'effacement")):
                for response in ("1 erase failed", "1", ""):
                    with self.subTest(command=command, language=language, response=response), patch.object(
                        i18n, "LANGUAGE", language
                    ):
                        self.operations.reset_mock()
                        self.operations.erase.return_value = response
                        result = self.execute(command)
                        self.assertTrue(result.startswith("1 "))
                        self.assertIn(expected, result)
                        self.assertEqual(self.steps(), ["erase"])

    # Vérifie que les commandes composites ne rappellent pas récursivement le répartiteur.
    def test_composite_commands_do_not_reenter_dispatcher(self):
        for command in (
            HVPPCommand.WRITE_VERIFY_MEMORY,
            HVPPCommand.ERASE_WRITE_MEMORY,
            HVPPCommand.ERASE_WRITE_VERIFY_MEMORY,
        ):
            with self.subTest(command=command), patch.object(
                self.programmer, "programmer_communicate",
                wraps=self.programmer.programmer_communicate,
            ) as dispatch:
                self.assertEqual(self.execute(command), "0")
                dispatch.assert_called_once_with(command, "flash:firmware.hex", self.progress, self.stop_event)

    # Vérifie qu'une erreur d'écriture est renvoyée sans lancer de vérification.
    def test_write_failure_prevents_verification(self):
        self.operations.write_flash.return_value = "1 write failed"
        for command, expected in (
            (HVPPCommand.WRITE_VERIFY_MEMORY, ["write_flash"]),
            (HVPPCommand.ERASE_WRITE_MEMORY, ["erase", "write_flash"]),
            (HVPPCommand.ERASE_WRITE_VERIFY_MEMORY, ["erase", "write_flash"]),
        ):
            with self.subTest(command=command):
                self.operations.reset_mock()
                self.assertEqual(self.execute(command), "1 write failed")
                self.assertEqual(self.steps(), expected)

    # Vérifie qu'un échec de vérification indique en anglais ou en français que l'écriture a réussi.
    def test_verification_failures_report_successful_write_in_both_languages(self):
        for language, expected in (("en", "write successful, but verification failed"), ("fr", "réussie, mais échec de la vérification")):
            for failure in ("1 mismatch", RuntimeError("CRC failure"), ValueError("Invalid HEX"), OSError("file unavailable")):
                with self.subTest(language=language, failure=failure), patch.object(i18n, "LANGUAGE", language):
                    self.operations.reset_mock()
                    self.operations.verify_flash.side_effect = failure if isinstance(failure, Exception) else None
                    self.operations.verify_flash.return_value = failure
                    with self.assertRaises(WriteVerificationError) as error:
                        self.execute(HVPPCommand.ERASE_WRITE_VERIFY_MEMORY)
                    self.assertIn(expected, str(error.exception))
                    self.assertEqual(self.steps(), ["erase", "write_flash", "verify_flash"])

    # Vérifie les demandes d'arrêt avant et entre les étapes ainsi que pendant la vérification.
    def test_stop_before_and_between_steps(self):
        for stop_after, expected in (
            (None, []),
            ("erase", ["erase"]),
            ("write_flash", ["erase", "write_flash"]),
            ("verify_flash", ["erase", "write_flash", "verify_flash"]),
        ):
            with self.subTest(stop_after=stop_after):
                self.operations.reset_mock(side_effect=True)
                self.stop_event.clear()
                if stop_after is None:
                    self.stop_event.set()
                elif stop_after == "verify_flash":
                    # Ici, la vérification est déjà en cours : elle simule elle-même
                    # une interruption du programmateur avec l'exception standard.
                    getattr(self.operations, stop_after).side_effect = RuntimeError("Operation stopped")
                else:
                    # Les autres étapes sont interrompues par l'événement d'arrêt :
                    # cette fonction active stop_event pendant l'opération simulée,
                    # puis retourne une réponse de succès qui ne sera pas poursuivie.
                    def stop(*args, **kwargs):
                        self.stop_event.set()
                        return "0"
                    getattr(self.operations, stop_after).side_effect = stop
                with self.assertRaisesRegex(RuntimeError, "^Operation stopped$") as error:
                    self.execute(HVPPCommand.ERASE_WRITE_VERIFY_MEMORY)
                self.assertNotIsInstance(error.exception, WriteVerificationError)
                self.assertEqual(self.steps(), expected)

    # Vérifie qu'une déconnexion série reste identifiable à chaque étape de la séquence.
    def test_disconnection_is_not_wrapped_as_verification_failure(self):
        for step in ("erase", "write_flash", "verify_flash"):
            with self.subTest(step=step):
                self.operations.reset_mock(side_effect=True)
                error = hvpp_gui.serial.SerialException("disconnected")
                getattr(self.operations, step).side_effect = error
                with self.assertRaises(hvpp_gui.serial.SerialException) as raised:
                    self.execute(HVPPCommand.ERASE_WRITE_VERIFY_MEMORY)
                self.assertIs(raised.exception, error)
                self.assertEqual(self.steps()[-1], step)

    # Vérifie que des paramètres invalides ou une mémoire autre que Flash n'effacent pas la puce.
    def test_invalid_erase_write_parameters_do_not_erase(self):
        for command in (HVPPCommand.ERASE_WRITE_MEMORY, HVPPCommand.ERASE_WRITE_VERIFY_MEMORY):
            for parameters in ("invalid", "flash:", "eeprom:firmware.hex", "unknown:firmware.hex"):
                with self.subTest(command=command, parameters=parameters):
                    with self.assertRaises(ValueError):
                        self.programmer.programmer_communicate(command, parameters)
                    self.operations.assert_not_called()
                    self.assertEqual(self.steps(), [])


class FlashWriteTests(unittest.TestCase):
    def setUp(self):
        self.language_patch = patch.object(i18n, "LANGUAGE", "en")
        self.language_patch.start()
        self.addCleanup(self.language_patch.stop)
        self.dialog_patch = patch("hvpp_gui.messagebox")
        self.dialogs = self.dialog_patch.start()
        self.addCleanup(self.dialog_patch.stop)
        self.gui = HVPPConfiguratorGUI.__new__(HVPPConfiguratorGUI)
        self.gui.root = Mock()
        self.gui.programmer = Mock()
        self.gui.programmer.programmer_communicate.return_value = "0"
        self.gui._operation_thread = None
        self.gui._stop_event = threading.Event()
        self.gui.operation_label = Mock()
        self.gui._set_busy = Mock()
        self.gui._set_controls_busy = Mock()
        self.gui._clear_progress = Mock()
        self.gui.auto_erase_var = Mock()
        self.gui.auto_erase_var.get.return_value = True
        self.pending = deque()
        self.gui.root.after.side_effect = lambda delay, callback, *args: self.pending.append((callback, args))

    def drain_callbacks(self):
        for _ in range(20):
            self.gui._operation_thread.join(timeout=2)
            self.assertFalse(self.gui._operation_thread.is_alive())
            if not self.pending:
                return
            callback, args = self.pending.popleft()
            callback(*args)
        self.fail("Background operation did not finish")

    def write_flash(self):
        with patch("hvpp_gui.filedialog.askopenfilename", return_value="firmware.hex"):
            self.gui._on_write_flash()
        self.drain_callbacks()

    def commands(self):
        return [entry.args[0] for entry in self.gui.programmer.programmer_communicate.call_args_list]

    # Vérifie que la GUI demande une seule commande d'effacement, écriture et vérification.
    def test_auto_erase_then_write_then_verify(self):
        self.write_flash()
        self.assertEqual(self.commands(), [HVPPCommand.ERASE_WRITE_VERIFY_MEMORY])
        self.dialogs.showinfo.assert_called_once()
        self.dialogs.showerror.assert_not_called()
        self.assertFalse(self.gui._busy)

    # Vérifie que la case décochée sélectionne l'écriture avec vérification sans effacement.
    def test_unchecked_option_writes_without_erase(self):
        self.gui.auto_erase_var.get.return_value = False
        self.write_flash()
        self.assertEqual(self.commands(), [HVPPCommand.WRITE_VERIFY_MEMORY])

    # Vérifie que la GUI affiche l'erreur du programmateur sans lancer une autre commande.
    def test_programmer_failure_is_reported_without_starting_another_command(self):
        self.gui.programmer.programmer_communicate.return_value = "1 write failed"
        self.write_flash()
        self.assertEqual(self.commands(), [HVPPCommand.ERASE_WRITE_VERIFY_MEMORY])
        self.dialogs.showerror.assert_called_once()
        self.dialogs.showinfo.assert_not_called()

    # Vérifie que l'échec de vérification est affiché comme avertissement sans nouvelle commande.
    def test_verification_warning_is_displayed_without_starting_another_command(self):
        self.gui.programmer.programmer_communicate.side_effect = WriteVerificationError("write OK; verify failed")
        self.write_flash()
        self.assertEqual(self.commands(), [HVPPCommand.ERASE_WRITE_VERIFY_MEMORY])
        self.dialogs.showwarning.assert_called_once_with("Warning", "write OK; verify failed")
        self.dialogs.showinfo.assert_not_called()
        self.assertFalse(self.gui._busy)

    # Vérifie que la GUI traite une déconnexion pendant la commande composite sans annoncer de succès.
    def test_disconnect_during_erase_prevents_write(self):
        self.gui._handle_disconnection = Mock()
        self.gui.programmer.programmer_communicate.side_effect = hvpp_gui.serial.SerialException("disconnected")
        self.write_flash()
        self.assertEqual(self.commands(), [HVPPCommand.ERASE_WRITE_VERIFY_MEMORY])
        self.gui._handle_disconnection.assert_called_once()
        self.dialogs.showinfo.assert_not_called()
        self.assertFalse(self.gui._busy)

    # Vérifie qu'annuler le choix du fichier n'envoie aucune commande au programmateur.
    def test_cancel_file_selection_does_not_erase(self):
        with patch("hvpp_gui.filedialog.askopenfilename", return_value=""):
            self.gui._on_write_flash()
        self.gui.programmer.programmer_communicate.assert_not_called()

    # Vérifie que l'écriture EEPROM ne sélectionne pas de commande d'effacement.
    def test_eeprom_write_does_not_erase(self):
        with patch("hvpp_gui.filedialog.askopenfilename", return_value="eeprom.hex"):
            self.gui._on_write_eeprom()
        self.drain_callbacks()
        self.assertEqual(self.commands(), [HVPPCommand.WRITE_VERIFY_MEMORY])


class InterfaceTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Graphical display unavailable: {error}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    # Vérifie que le titre et la fenêtre À propos utilisent la même version dans les deux langues.
    def test_application_version_is_shared_across_localized_windows(self):
        for language, title, version_text in (
            ("en", "AVR Micro Processor HVPP Configurator GUI v9.42 (Python Edition)",
             "Version 9.42 (Python Edition)"),
            ("fr", "Configurateur HVPP de microcontrôleurs AVR v9.42 (édition Python)",
             "Version 9.42 (édition Python)"),
        ):
            with self.subTest(language=language), patch.object(i18n, "LANGUAGE", language), patch.object(
                hvpp_gui, "LANGUAGE", language
            ), patch.object(hvpp_gui, "APP_VERSION", "9.42"), patch.object(
                AtmelHighVoltageParallelProgrammer, "get_available_ports", return_value=[]
            ):
                gui = HVPPConfiguratorGUI(self.root)
                self.assertEqual(self.root.title(), title)
                gui._on_about()
                about = next(widget for widget in self.root.winfo_children() if isinstance(widget, tk.Toplevel))
                self.assertIn(version_text, [
                    widget.cget("text") for widget in about.winfo_children() if isinstance(widget, tk.Label)
                ])
                for widget in self.root.winfo_children():
                    widget.destroy()

    # Vérifie les textes des widgets mémoire et la case Auto Erase dans les deux langues.
    def test_memory_widgets_are_localized(self):
        for language, read_label, checkbox_label in (
            ("en", "Read Flash Memory", "Auto Erase"),
            ("fr", "Lire la mémoire Flash", "Effacement automatique"),
        ):
            with self.subTest(language=language), patch.object(i18n, "LANGUAGE", language), patch.object(
                hvpp_gui, "LANGUAGE", language
            ), patch.object(AtmelHighVoltageParallelProgrammer, "get_available_ports", return_value=[]), patch(
                "hvpp_gui.messagebox"
            ):
                gui = HVPPConfiguratorGUI(self.root)
                self.assertTrue(gui.auto_erase_var.get())
                self.assertEqual(gui.read_flash_btn.cget("text"), read_label)
                self.assertEqual(gui.auto_erase_check.cget("text"), checkbox_label)
                self.assertEqual(gui.auto_erase_check.grid_info()["row"],
                                 gui.read_flash_btn.grid_info()["row"] + 1)
                self.assertEqual(gui.auto_erase_check.grid_info()["column"],
                                 gui.read_flash_btn.grid_info()["column"])
                self.assertEqual(self.root.tk.call("::msgcat::mclocale"), language)
                for widget in self.root.winfo_children():
                    widget.destroy()

    # Vérifie que le contrôle Auto Erase suit l'état occupé de l'application.
    def test_auto_erase_control_follows_busy_state(self):
        with patch.object(i18n, "LANGUAGE", "en"), patch.object(
            hvpp_gui, "LANGUAGE", "en"
        ), patch.object(AtmelHighVoltageParallelProgrammer, "get_available_ports", return_value=[]):
            gui = HVPPConfiguratorGUI(self.root)
            gui._update_connection_state(True)
            self.assertFalse(gui.auto_erase_check.instate(["disabled"]))
            gui._set_controls_busy(True)
            self.assertTrue(gui.auto_erase_check.instate(["disabled"]))
            gui._set_controls_busy(False)
            self.assertFalse(gui.auto_erase_check.instate(["disabled"]))

    # Vérifie que les infobulles de fuses sont traduites selon la langue active.
    def test_fuse_tooltips_are_localized(self):
        for language, clock_label in (
            ("en", "Clock source"),
            ("fr", "Source d'horloge"),
        ):
            with self.subTest(language=language), patch.object(i18n, "LANGUAGE", language), patch.object(
                hvpp_gui, "LANGUAGE", language
            ), patch.object(AtmelHighVoltageParallelProgrammer, "get_available_ports", return_value=[]):
                gui = HVPPConfiguratorGUI(self.root)
                tooltip = gui.fuse_defs.get_fuse_tooltip("ATMEGA1284(P)", "low", "00")
                self.assertIn(clock_label, tooltip)
                for widget in self.root.winfo_children():
                    widget.destroy()

    # Vérifie qu'une écriture Flash sans connexion affiche l'avertissement localisé.
    def test_write_flash_requires_connection(self):
        with patch.object(i18n, "LANGUAGE", "en"), patch.object(
            hvpp_gui, "LANGUAGE", "en"
        ), patch.object(AtmelHighVoltageParallelProgrammer, "get_available_ports", return_value=[]), patch(
            "hvpp_gui.messagebox"
        ) as dialogs:
            gui = HVPPConfiguratorGUI(self.root)
            gui._on_write_flash()
            dialogs.showwarning.assert_called_once_with(
                i18n._("Warning"), i18n._("Please connect to the programmer first.")
            )

    # Vérifie qu'une écriture en arrière-plan lance une seule commande composite.
    def test_threaded_flash_write_uses_one_composite_command(self):
        with patch.object(i18n, "LANGUAGE", "en"), patch.object(
            hvpp_gui, "LANGUAGE", "en"
        ), patch.object(AtmelHighVoltageParallelProgrammer, "get_available_ports", return_value=[]), patch(
            "hvpp_gui.messagebox"
        ) as dialogs:
            gui = HVPPConfiguratorGUI(self.root)
            gui.programmer = Mock()
            gui.programmer.programmer_communicate.return_value = "0"
            dialogs.showinfo.side_effect = lambda *args: self.root.quit()
            dialogs.showerror.side_effect = lambda *args: self.root.quit()
            timeout = self.root.after(5000, self.root.quit)
            try:
                with patch("hvpp_gui.filedialog.askopenfilename", return_value="firmware.hex"):
                    gui._on_write_flash()
                self.root.mainloop()
                gui._operation_thread.join(timeout=2)
                self.assertFalse(gui._operation_thread.is_alive())
            finally:
                self.root.after_cancel(timeout)
            self.assertEqual(
                [entry.args[0] for entry in gui.programmer.programmer_communicate.call_args_list],
                [HVPPCommand.ERASE_WRITE_VERIFY_MEMORY],
            )
            dialogs.showinfo.assert_called_once_with(
                i18n._("Success"),
                i18n._("{memory} memory write and verification successful!", memory="Flash"),
            )
            dialogs.showerror.assert_not_called()

    # Vérifie la validation du nombre de pages et les textes français de la boîte de dialogue.
    def test_page_count_validation_and_cancel_are_localized(self):
        with patch.object(i18n, "LANGUAGE", "fr"), patch.object(
            PageCountDialog, "wait_window"
        ), patch("hvpp_gui.messagebox.showerror") as showerror:
            dialog = PageCountDialog(self.root, 16)  # 16 pages maximum
            self.addCleanup(dialog.destroy)
            for text in ("abc", "0", "17"):
                # Teste la validation avec des valeurs incorrectes.
                dialog.entry.delete(0, tk.END)  # Supprime le contenu actuel
                dialog.entry.insert(0, text)
                self.assertFalse(dialog.validate())
            # Vérifie que le message d'erreur est affiché pour les valeurs incorrectes.
            self.assertIn("Saisissez un entier", showerror.call_args.args[1])

            dialog.entry.delete(0, tk.END)  # Supprime le contenu actuel
            # Insère une valeur correcte pour la validation.
            dialog.entry.insert(0, "16")
            self.assertTrue(dialog.validate())
            self.assertEqual(dialog.result, 16)

            # Vérifie que le bouton Annuler est correctement localisé en français.
            buttons = dialog.winfo_children()[-1].winfo_children()
            self.assertEqual(buttons[-1].cget("text"), "Annuler")


if __name__ == "__main__":
    unittest.main()
