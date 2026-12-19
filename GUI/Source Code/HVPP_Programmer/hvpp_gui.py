#!/usr/bin/env python3
"""
AVR High Voltage Parallel Programmer GUI
Cross-platform GUI using tkinter (compatible with Windows, Linux x86_64, Linux ARM64)
"""

import sys
import threading
import json
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, simpledialog
from pathlib import Path
from typing import Optional, Callable, Union
from hvpp_programmer import AtmelHighVoltageParallelProgrammer, HVPPCommand, WriteVerificationError
from i18n import LANGUAGE, _
import serial

APP_VERSION = "1.0"

# Debug messages control variable
DEBUG_PRINT = False


class ToolTip:
    """Create a tooltip (info-bubble) for a given widget"""

    def __init__(self, widget, text: Union[str, Callable[[], str]], delay: int = 500):
        """
        Args:
            widget: The widget to attach the tooltip to
            text: Text to display in the tooltip (string or callable returning string)
            delay: Delay in milliseconds before showing tooltip
        """
        self.widget = widget
        self.text_source = text
        self.delay = delay
        self.tip_window = None
        self.timer_id = None

        # Bind events
        self.widget.bind("<Enter>", self._on_enter)
        self.widget.bind("<Leave>", self._on_leave)
        self.widget.bind("<Button>", self._on_leave)

    def _on_enter(self, event=None):
        """Mouse enters widget - schedule tooltip display"""
        self._cancel_timer()
        self.timer_id = self.widget.after(self.delay, self._show_tip)

    def _on_leave(self, event=None):
        """Mouse leaves widget or button pressed - hide tooltip"""
        self._cancel_timer()
        self._hide_tip()

    def _cancel_timer(self):
        """Cancel scheduled tooltip display"""
        if self.timer_id:
            self.widget.after_cancel(self.timer_id)
            self.timer_id = None

    def _show_tip(self):
        """Display the tooltip"""
        # Get text (call function if callable)
        text = self.text_source() if callable(self.text_source) else self.text_source

        if self.tip_window or not text:
            return

        # Get widget position
        x = self.widget.winfo_rootx() + 20
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 5

        # Create tooltip window
        self.tip_window = tw = tk.Toplevel(self.widget)
        tw.wm_overrideredirect(True)  # Remove window decorations
        tw.wm_geometry(f"+{x}+{y}")

        # Create label with tooltip text
        label = tk.Label(
            tw,
            text=text,
            justify=tk.LEFT,
            background="#ffffe0",
            relief=tk.SOLID,
            borderwidth=1,
            font=("Arial", 9, "normal"),
            padx=4,
            pady=2
        )
        label.pack()

    def _hide_tip(self):
        """Hide the tooltip"""
        if self.tip_window:
            self.tip_window.destroy()
            self.tip_window = None


class PageCountDialog(simpledialog.Dialog):
    """Localized page-count entry, including buttons and validation errors."""

    def __init__(self, parent: tk.Tk, total_pages: int):
        self.total_pages = total_pages
        self.result: Optional[int] = None
        super().__init__(parent, _("Number of pages"))

    def body(self, master):
        ttk.Label(master, text=_("Number of pages to read (1-{total}):", total=self.total_pages)).pack()
        self.entry = ttk.Entry(master)
        self.entry.insert(0, str(self.total_pages))
        self.entry.select_range(0, tk.END)
        self.entry.pack(pady=5)
        return self.entry

    def buttonbox(self):
        buttons = ttk.Frame(self)
        ttk.Button(buttons, text=_("OK"), command=self.ok).pack(side=tk.LEFT, padx=5)
        ttk.Button(buttons, text=_("Cancel"), command=self.cancel).pack(side=tk.LEFT, padx=5)
        buttons.pack(pady=5)
        self.bind("<Return>", self.ok)
        self.bind("<Escape>", self.cancel)

    def validate(self):
        try:
            value = int(self.entry.get())
        except ValueError:
            value = None
        if value is None or not 1 <= value <= self.total_pages:
            messagebox.showerror(
                _("Invalid value"),
                _("Enter an integer between 1 and {total}.", total=self.total_pages),
                parent=self,
            )
            return False
        self.result = value
        return True


class FuseDefinitions:
    """Manage fuse/lock definitions from JSON file"""

    def __init__(self, json_path: Path):
        """
        Args:
            json_path: Path to the fuse definitions JSON file
        """
        self.definitions = {}
        self._load_definitions(json_path)

    def _load_definitions(self, json_path: Path):
        """Load fuse definitions from JSON file"""
        try:
            if json_path.exists():
                with open(json_path, 'r', encoding='utf-8') as f:
                    self.definitions = json.load(f)
        except Exception as e:
            if DEBUG_PRINT:
                print(f"Error loading fuse definitions: {e}")
            self.definitions = {}

    def get_fuse_tooltip(self, chip: str, fuse_type: str, current_value: Optional[str] = None) -> str:
        """
        Generate tooltip text for a fuse/lock byte

        Args:
            chip: Chip name (e.g., "ATMEGA1284(P)")
            fuse_type: Type of fuse ("low", "high", "ext", "lock")
            current_value: Current hex value (e.g., "0xFF") to highlight in tooltip

        Returns:
            Formatted tooltip text or empty string if no definition available
        """
        # Check if chip exists in definitions
        if chip not in self.definitions:
            return ""

        # Check if fuse type exists for this chip
        if fuse_type not in self.definitions[chip]:
            return ""

        # Parse current value if provided
        current_byte = None
        if current_value:
            try:
                # Remove "0x" prefix if present and convert to int
                val_str = current_value.strip()
                if val_str.lower().startswith("0x"):
                    current_byte = int(val_str, 16)
                else:
                    current_byte = int(val_str, 16)
            except (ValueError, AttributeError):
                current_byte = None

        # Build tooltip text
        lines = []
        fuse_groups = self.definitions[chip][fuse_type]

        for group in fuse_groups:
            bits = group["bits"]
            label = _(group.get("label", ""))
            values = group.get("values", {})

            # Format bit range
            if len(bits) == 1:
                bit_range = f"Bit {bits[0]}"
            else:
                bit_range = f"Bits {bits[0]}-{bits[-1]}"

            # Add group header
            if label:
                lines.append(f"═══ {bit_range}: {label} ═══")
            else:
                lines.append(f"═══ {bit_range} ═══")

            # Extract current value for this bit group
            current_group_value = None
            if current_byte is not None:
                current_group_value = self._extract_bits(current_byte, bits)

            # Add values
            # Get max value for this bit group
            max_value = (1 << len(bits)) - 1

            for i in range(max_value + 1):
                value_str = str(i)
                if value_str in values:
                    label_text = _(values[value_str])
                    # Highlight current value
                    if current_group_value == i:
                        lines.append(f"  → {i}: {label_text}")
                    else:
                        lines.append(f"    {i}: {label_text}")
                else:
                    # Only show reserved if it's the current value
                    if current_group_value == i:
                        lines.append(f"  → {i}: " + _("Reserved"))

            lines.append("")  # Empty line between groups

        return "\n".join(lines).rstrip()

    def _extract_bits(self, byte_value: int, bits: list) -> int:
        """
        Extract specific bits from a byte value

        Args:
            byte_value: The byte value (0-255)
            bits: List of bit positions (0-7, from LSB to MSB)

        Returns:
            The extracted value
        """
        result = 0
        for i, bit_pos in enumerate(bits):
            if byte_value & (1 << bit_pos):
                result |= (1 << i)
        return result


class HVPPConfiguratorGUI:
    """Main GUI application for HVPP Configurator"""

    # Available chip types
    CHIP_TYPES = [
        "ATMEGA8(A)(L)",
        "ATMEGA48",
        "ATMEGA168(P)(PA)",
        "ATMEGA328(P)",
        "ATTINY2313(V)",
        "ATMEGA1284(P)"
    ]

    @staticmethod
    def _parse_programmer_response(response: Optional[str]) -> tuple[bool, str]:
        """
        Parse programmer response to check success/failure and extract error message

        Args:
            response: Response from programmer

        Returns:
            Tuple of (success: bool, message: str)
            - If response is "0", returns (True, "")
            - If response is "1 <message>", returns (False, "<message>")
            - If response is "1" alone, returns (False, "")
            - Otherwise returns (False, "")
        """
        if not response:
            return (False, "")

        if response == "0":
            return (True, "")

        if response.startswith("1 "):
            # Extract error message after "1 "
            error_msg = response[2:].strip()
            return (False, error_msg)

        if response == "1":
            return (False, "")

        # Unexpected response
        return (False, "")

    def _handle_programmer_response(
        self,
        result: Optional[str],
        success_message: str,
        error_context: str = "",
        success_title: str = "",
        generic_error: str = "",
        use_toast: bool = False
    ) -> bool:
        """
        Handle programmer response: parse it and show appropriate message

        Args:
            result: Response from programmer
            success_message: Message to show on success
            error_context: Context for error message (e.g., "write low fuse")
            success_title: Title for success dialog ("Information" or "Success")
            generic_error: Generic error message if no specific error from programmer
            use_toast: If True, show success as toast notification instead of messagebox

        Returns:
            True if success, False otherwise
        """
        success, error_msg = self._parse_programmer_response(result)
        if success:
            if use_toast:
                self._show_toast(success_message, bg_color="#4CAF50")
            else:
                messagebox.showinfo(success_title or _("Information"), success_message)
            return True
        else:
            # Clear input buffer on error
            if self.programmer:
                self.programmer._clear_input_buffer()

            box_details: str
            if error_msg:
                if error_context:
                    box_details = _("Failed to {context}: {error}", context=error_context, error=error_msg)
                else:
                    box_details = error_msg
            else:
                box_details = generic_error or _("Error communicating with the programmer.")
            messagebox.showerror(_("Error"), box_details)
            return False

    def __init__(self, root: tk.Tk):
        """
        Initialize the GUI

        Args:
            root: Tkinter root window
        """
        self.root = root
        self.root.tk.call("::msgcat::mclocale", LANGUAGE)
        self.root.title(_("AVR Micro Processor HVPP Configurator GUI v{version} (Python Edition)", version=APP_VERSION))
        self.root.resizable(False, False)

        # Set application icon (extracted from original C# resources)
        try:
            base_path = Path(__file__).parent
            if sys.platform.startswith("win"):
                icon_path = base_path / "app_icon.ico"
                if icon_path.exists():
                    self.root.iconbitmap(str(icon_path))
                elif DEBUG_PRINT:
                    print("Windows icon file not found.")
            else:
                icon_path = base_path / "app_icon.png"
                if icon_path.exists():
                    self._icon_image = tk.PhotoImage(file=str(icon_path))
                    self.root.iconphoto(True, self._icon_image)
                elif DEBUG_PRINT:
                    print("Linux icon file not found.")
        except Exception as ex:
            if DEBUG_PRINT:
                print(f"Failed to set icon: {ex}")

        self.programmer: Optional[AtmelHighVoltageParallelProgrammer] = None
        self._operation_thread: Optional[threading.Thread] = None

        # Load fuse definitions
        base_path = Path(__file__).parent
        fuse_definitions_path = base_path / "fuse_definitions.json"
        self.fuse_defs = FuseDefinitions(fuse_definitions_path)
        self._stop_event = threading.Event()
        self._busy = False
        self._is_connected = False  # Track connection state
        self._toast_timer = None  # Timer for toast notifications

        self._create_widgets()
        self._load_ports()

        self._init_busy_widgets()

        # Initialize to disconnected state
        self._update_connection_state(False)

        # Handle window close
        self.root.protocol("WM_DELETE_WINDOW", self._on_closing)

    def _create_widgets(self):
        """Create all GUI widgets"""

        # ===== Toast Notification Container (hidden by default) =====
        self.toast_frame = tk.Frame(self.root, bg="#4CAF50", relief=tk.RAISED, borderwidth=2)
        self.toast_label = tk.Label(
            self.toast_frame,
            text="",
            bg="#4CAF50",
            fg="white",
            font=("Arial", 10, "bold"),
            padx=20,
            pady=8
        )
        self.toast_label.pack()
        # Toast is not gridded yet, will be shown when needed

        # ===== Menu Bar =====
        menubar = tk.Menu(self.root)
        self.root.config(menu=menubar)

# Tools Menu
        outils_menu = tk.Menu(menubar, tearoff=0)
        menubar.add_cascade(label=_("Tools"), menu=outils_menu)

        # Programmer Log option (disabled by default)
        outils_menu.add_command(label=_("Programmer Log"), command=self._on_log_programmer, state="disabled")
        self.log_menu_item = outils_menu
        self.log_menu_index = 0  # Option index in menu

        outils_menu.add_separator()
        outils_menu.add_command(label=_("Quit"), command=self._on_exit)

# Help Menu
        aide_menu = tk.Menu(menubar, tearoff=0)
        menubar.add_cascade(label=_("Help"), menu=aide_menu)
        aide_menu.add_command(label=_("About"), command=self._on_about)

        # ===== ATMEL Chip Section =====
        chip_frame = ttk.LabelFrame(self.root, text=_("ATMEL Chip"), padding=10)
        chip_frame.grid(row=0, column=0, padx=10, pady=5, sticky="ew")

        # Target Chip
        ttk.Label(chip_frame, text=_("Target Chip:")).grid(row=0, column=0, sticky="w", padx=5)
        self.chip_combo = ttk.Combobox(chip_frame, values=self.CHIP_TYPES, state="readonly", width=18)
        self.chip_combo.grid(row=0, column=1, padx=5)

        # Port
        ttk.Label(chip_frame, text=_("Port:")).grid(row=0, column=2, sticky="w", padx=5)
        self.port_combo = ttk.Combobox(chip_frame, state="readonly", width=10)
        self.port_combo.grid(row=0, column=3, padx=5)

        # Refresh Ports button
        self.refresh_ports_btn = ttk.Button(chip_frame, text="⟳", width=3, command=self._on_refresh_ports)
        self.refresh_ports_btn.grid(row=0, column=4, padx=(0, 5))
        ToolTip(self.refresh_ports_btn, _("Refresh the serial port list"))

        # Connect button
        self.connect_btn = ttk.Button(chip_frame, text=_("Connect"), command=self._on_connect)
        self.connect_btn.grid(row=0, column=5, padx=5)

        # Chip Signature
        ttk.Label(chip_frame, text=_("Chip Signature:")).grid(row=0, column=6, sticky="w", padx=5)
        self.signature_entry = ttk.Entry(chip_frame, width=12, justify="center")
        self.signature_entry.grid(row=0, column=7, padx=5)

        # Read Signature button
        self.read_sig_btn = ttk.Button(chip_frame, text=_("Read Signature"), command=self._on_read_signature)
        self.read_sig_btn.grid(row=0, column=8, padx=5)

        # ===== Chip Functions Section =====
        func_frame = ttk.LabelFrame(self.root, text=_("Chip Functions"), padding=10)
        func_frame.grid(row=1, column=0, padx=10, pady=5, sticky="ew")

        # Calibration Byte
        ttk.Label(func_frame, text=_("Calibration Byte:")).grid(row=0, column=0, sticky="w", padx=5)
        self.calibration_entry = ttk.Entry(func_frame, width=10, justify="center")
        self.calibration_entry.grid(row=0, column=1, padx=5)

        # Read Calibration button
        self.read_cal_btn = ttk.Button(func_frame, text=_("Read Calibration Byte"), command=self._on_read_calibration)
        self.read_cal_btn.grid(row=0, column=2, padx=5)

        # Erase Chip button
        self.erase_btn = ttk.Button(func_frame, text=_("Erase Chip"), command=self._on_erase_chip)
        self.erase_btn.grid(row=0, column=3, padx=5)

        # Write Lock Byte button
        self.lock_btn = ttk.Button(func_frame, text=_("Write Lock Byte"), command=self._on_write_lock)
        self.lock_btn.grid(row=0, column=4, padx=5)

        # ===== Fuse Settings Section =====
        fuse_frame = ttk.LabelFrame(self.root, text=_("Fuse Settings"), padding=10)
        fuse_frame.grid(row=2, column=0, padx=10, pady=5, sticky="ew")

        # Low Fuse
        ttk.Label(fuse_frame, text=_("Low Fuse:")).grid(row=0, column=0, sticky="w", padx=5)
        self.lfuse_entry = ttk.Entry(fuse_frame, width=10, justify="center")
        self.lfuse_entry.grid(row=0, column=1, padx=5)
        ToolTip(self.lfuse_entry, lambda: self.fuse_defs.get_fuse_tooltip(
            self.chip_combo.get(), "low", self.lfuse_entry.get()))

        # High Fuse
        ttk.Label(fuse_frame, text=_("High Fuse:")).grid(row=0, column=2, sticky="w", padx=5)
        self.hfuse_entry = ttk.Entry(fuse_frame, width=10, justify="center")
        self.hfuse_entry.grid(row=0, column=3, padx=5)
        ToolTip(self.hfuse_entry, lambda: self.fuse_defs.get_fuse_tooltip(
            self.chip_combo.get(), "high", self.hfuse_entry.get()))

        # Extended Fuse
        ttk.Label(fuse_frame, text=_("Extended Fuse:")).grid(row=0, column=4, sticky="w", padx=5)
        self.efuse_entry = ttk.Entry(fuse_frame, width=10, justify="center")
        self.efuse_entry.grid(row=0, column=5, padx=5)
        ToolTip(self.efuse_entry, lambda: self.fuse_defs.get_fuse_tooltip(
            self.chip_combo.get(), "ext", self.efuse_entry.get()))

        # Lock Byte
        ttk.Label(fuse_frame, text=_("Lock Byte:")).grid(row=0, column=6, sticky="w", padx=5)
        self.lock_entry = ttk.Entry(fuse_frame, width=10, justify="center")
        self.lock_entry.grid(row=0, column=7, padx=5)
        ToolTip(self.lock_entry, lambda: self.fuse_defs.get_fuse_tooltip(
            self.chip_combo.get(), "lock", self.lock_entry.get()))

        # Read Fuses button
        self.read_fuses_btn = ttk.Button(fuse_frame, text=_("Read Fuses"), command=self._on_read_fuses)
        self.read_fuses_btn.grid(row=0, column=8, padx=5)

        # Write buttons
        self.write_lfuse_btn = ttk.Button(fuse_frame, text=_("Write Low Fuse"), command=self._on_write_lfuse)
        self.write_lfuse_btn.grid(row=1, column=0, columnspan=2, padx=5, pady=5)

        self.write_hfuse_btn = ttk.Button(fuse_frame, text=_("Write High Fuse"), command=self._on_write_hfuse)
        self.write_hfuse_btn.grid(row=1, column=2, columnspan=2, padx=5, pady=5)

        self.write_efuse_btn = ttk.Button(fuse_frame, text=_("Write Extended Fuse"), command=self._on_write_efuse)
        self.write_efuse_btn.grid(row=1, column=4, columnspan=2, padx=5, pady=5)

        # ===== Memory Operations Section =====
        memory_frame = ttk.LabelFrame(self.root, text=_("Memory Operations"), padding=10)
        memory_frame.grid(row=3, column=0, padx=10, pady=5, sticky="ew")

        # Flash memory buttons (column 0-1)
        self.read_flash_btn = ttk.Button(memory_frame, text=_("Read Flash Memory"), command=self._on_read_flash)
        self.read_flash_btn.grid(row=0, column=0, padx=5, pady=5)

        self.auto_erase_var = tk.BooleanVar(master=self.root, value=True)
        self.auto_erase_check = ttk.Checkbutton(memory_frame, text=_("Auto Erase"), variable=self.auto_erase_var)
        self.auto_erase_check.grid(row=1, column=0, padx=5, pady=5)
        ToolTip(self.auto_erase_check, _("Auto erase before write flash memory"))

        self.write_flash_btn = ttk.Button(memory_frame, text=_("Write Flash Memory"), command=self._on_write_flash)
        self.write_flash_btn.grid(row=0, column=1, padx=5, pady=5)

        self.verify_flash_btn = ttk.Button(memory_frame, text=_("Verify Flash Memory"), command=self._on_verify_flash)
        self.verify_flash_btn.grid(row=1, column=1, padx=5, pady=5)

        # EEPROM memory buttons (column 2-3)
        self.read_eeprom_btn = ttk.Button(memory_frame, text=_("Read EEPROM Memory"), command=self._on_read_eeprom)
        self.read_eeprom_btn.grid(row=0, column=2, padx=5, pady=5)

        self.write_eeprom_btn = ttk.Button(memory_frame, text=_("Write EEPROM Memory"), command=self._on_write_eeprom)
        self.write_eeprom_btn.grid(row=0, column=3, padx=5, pady=5)

        self.verify_eeprom_btn = ttk.Button(memory_frame, text=_("Verify EEPROM Memory"), command=self._on_verify_eeprom)
        self.verify_eeprom_btn.grid(row=1, column=3, padx=5, pady=5)

        # Stop button
        self.stop_btn = ttk.Button(memory_frame, text=_("Stop"), command=self._on_stop, state="disabled")
        self.stop_btn.grid(row=0, column=4, padx=5, pady=5)

        # Progress bar for memory operations
        self.progress_bar = ttk.Progressbar(memory_frame, orient="horizontal", mode="determinate", length=300)
        self.progress_bar.grid(row=2, column=0, columnspan=5, sticky="ew", padx=5, pady=(5, 0))
        self.operation_label = ttk.Label(memory_frame, text="")
        self.operation_label.grid(row=3, column=0, columnspan=5, sticky="w", padx=5, pady=(0, 2))
        self.progress_label = ttk.Label(memory_frame, text="")
        self.progress_label.grid(row=4, column=0, columnspan=5, sticky="w", padx=5, pady=(0, 5))

        # ===== Bottom Buttons =====
        button_frame = ttk.Frame(self.root)
        button_frame.grid(row=4, column=0, padx=10, pady=10, sticky="e")

        self.disconnect_btn = ttk.Button(button_frame, text=_("Disconnect"), command=self._on_disconnect)
        self.disconnect_btn.grid(row=0, column=0, padx=5)

        self.exit_btn = ttk.Button(button_frame, text=_("Exit"), command=self._on_exit)
        self.exit_btn.grid(row=0, column=1, padx=5)

    def _load_ports(self):
        """Load available serial ports"""
        ports = AtmelHighVoltageParallelProgrammer.get_available_ports()
        self.port_combo['values'] = ports
        if ports:
            self.port_combo.current(0)

    def _on_refresh_ports(self):
        """Refresh the list of available serial ports"""
        current_selection = self.port_combo.get()
        self._load_ports()

        # Try to restore previous selection if still available
        if current_selection in self.port_combo['values']:
            self.port_combo.set(current_selection)

        # Show brief feedback
        original_text = self.refresh_ports_btn.cget("text")
        self.refresh_ports_btn.config(text="✓")
        self.root.after(500, lambda: self.refresh_ports_btn.config(text=original_text))

    def _init_busy_widgets(self):
        """Initialize widget tracking (kept for compatibility but no longer used)."""
        # This method is kept for compatibility but widget state management
        # is now handled by _update_connection_state() and _set_controls_busy()
        pass

    def _set_connection_controls(self, enabled: bool):
        """Enable or disable connection interface controls.

        Args:
            enabled: True to enable controls, False to disable
        """
        state = "readonly" if enabled else "disabled"
        self.chip_combo.config(state=state)
        self.port_combo.config(state=state)

        btn_state = "normal" if enabled else "disabled"
        self.refresh_ports_btn.config(state=btn_state)
        self.connect_btn.config(state=btn_state)

    def _set_operation_controls(self, enabled: bool):
        """Enable or disable programmer operation controls.

        Args:
            enabled: True to enable controls, False to disable
        """
        state = "normal" if enabled else "disabled"

        # Programmer operation buttons
        self.disconnect_btn.config(state=state)
        self.read_sig_btn.config(state=state)
        self.read_cal_btn.config(state=state)
        self.erase_btn.config(state=state)
        self.lock_btn.config(state=state)
        self.read_fuses_btn.config(state=state)
        self.write_lfuse_btn.config(state=state)
        self.write_hfuse_btn.config(state=state)
        self.write_efuse_btn.config(state=state)

        # Memory operation buttons
        self.read_flash_btn.config(state=state)
        self.auto_erase_check.config(state=state)
        self.write_flash_btn.config(state=state)
        self.verify_flash_btn.config(state=state)
        self.read_eeprom_btn.config(state=state)
        self.write_eeprom_btn.config(state=state)
        self.verify_eeprom_btn.config(state=state)

    def _set_controls_busy(self, busy: bool):
        """Enable/disable controls during long-running operations."""
        if busy:
            # Disable all controls
            self._set_connection_controls(False)
            self._set_operation_controls(False)
            self.log_menu_item.entryconfig(self.log_menu_index, state="disabled")
            self.stop_btn.config(state="normal")
        else:
            # Restore state based on connection status
            self.stop_btn.config(state="disabled")
            self._update_connection_state(self._is_connected)

    def _clear_progress(self):
        """Clear progress bar and labels."""
        self.progress_bar["value"] = 0
        self.operation_label.config(text="")
        self.progress_label.config(text="")

    def _clear_data_fields(self):
        """Clear all data display fields (signature, calibration, fuses, lock)"""
        self.signature_entry.delete(0, tk.END)
        self.calibration_entry.delete(0, tk.END)
        self.lfuse_entry.delete(0, tk.END)
        self.hfuse_entry.delete(0, tk.END)
        self.efuse_entry.delete(0, tk.END)
        self.lock_entry.delete(0, tk.END)

    def _show_toast(self, message: str, bg_color: str = "#4CAF50", duration: int = 5000):
        """
        Display a temporary toast notification at the top of the window

        Args:
            message: Message to display
            bg_color: Background color (default: green #4CAF50 for success)
            duration: Duration in milliseconds (default: 5000ms = 5 seconds)
        """
        # Cancel any existing timer
        if self._toast_timer:
            self.root.after_cancel(self._toast_timer)

        # Update toast appearance
        self.toast_frame.config(bg=bg_color)
        self.toast_label.config(text=message, bg=bg_color, fg="white")

        # Force widget update to calculate proper size
        self.toast_frame.update_idletasks()

        # Show toast at top center using place (overlay)
        self.root.update_idletasks()  # Update to get proper window dimensions

        # Position at top right, below the menu bar (10 pixels from top, 10 pixels from right)
        self.toast_frame.place(relx=1.0, y=10, anchor="ne", x=-10)

        # Raise toast above all other widgets
        self.toast_frame.lift()

        # Force display update
        self.root.update()

        # Schedule auto-hide
        self._toast_timer = self.root.after(duration, self._hide_toast)

    def _hide_toast(self):
        """Hide the toast notification"""
        self.toast_frame.place_forget()
        self._toast_timer = None

    def _update_connection_state(self, connected: bool):
        """
        Update widget states based on connection status

        Args:
            connected: True if programmer is connected, False otherwise
        """
        self._is_connected = connected

        if connected:
            # Enable Programmer Log menu option
            self.log_menu_item.entryconfig(self.log_menu_index, state="normal")

            # Disable connection controls, enable operation controls
            self._set_connection_controls(False)
            self._set_operation_controls(True)
        else:
            # Disable Programmer Log menu option
            self.log_menu_item.entryconfig(self.log_menu_index, state="disabled")

            # Clear all data fields
            self._clear_data_fields()

            # Enable connection controls, disable operation controls
            self._set_connection_controls(True)
            self._set_operation_controls(False)

    def _handle_disconnection(self):
        """Handle programmer disconnection (e.g., cable unplugged, port unavailable)"""
        if self.programmer:
            try:
                self.programmer.close()
            except:
                pass
            self.programmer = None

        # Update to disconnected state (includes menu, fields clearing, and buttons)
        self._update_connection_state(False)

        messagebox.showerror(_("Connection Lost"),
            _("Connection to the programmer has been lost.\n\nPlease check the cable and reconnect."))

    def _on_connect(self):
        """Handle Connect button click"""
        chip = self.chip_combo.get()
        port = self.port_combo.get()

        if not chip or not port:
            messagebox.showerror(_("Error"),
                _("Please select the chip and serial port before connecting to the programmer."))
            return

        try:
            if self.programmer:
                self.programmer.close()

            self.programmer = AtmelHighVoltageParallelProgrammer(port, chip)

            result = self.programmer.programmer_communicate(HVPPCommand.OPEN, "")

            if self._handle_programmer_response(
                result,
                _("✓ HVPP mode enabled successfully"),
                error_context=_("enable HVPP mode"),
                use_toast=True
            ):
                # Update to connected state (includes enabling Programmer Log menu)
                self._update_connection_state(True)
        except serial.SerialException as e:
            # Port already in use or unavailable
            error_msg = str(e)
            if "Access is denied" in error_msg or "Permission denied" in error_msg:
                messagebox.showerror(_("Error"),
                    _("Port {port} is already in use by another application.\n\nPlease close the other application and try again.", port=port))
            else:
                messagebox.showerror(_("Error"), _("Serial port error: {error}", error=error_msg))
            # Ensure disconnected state
            self._update_connection_state(False)
            if self.programmer:
                try:
                    self.programmer.close()
                except:
                    pass
                self.programmer = None
        except Exception as e:
            messagebox.showerror(_("Error"), _("Failed to connect: {error}", error=str(e)))
            # Ensure disconnected state
            self._update_connection_state(False)
            if self.programmer:
                try:
                    self.programmer.close()
                except:
                    pass
                self.programmer = None

    def _on_read_signature(self):
        """Handle Read Signature button click"""
        if not self.programmer:
            messagebox.showwarning(_("Warning"), _("Please connect to the programmer first."))
            return

        try:
            result = self.programmer.programmer_communicate(HVPPCommand.READ_SIGNATURE, "")
            self.signature_entry.delete(0, tk.END)
            self.signature_entry.insert(0, result)
        except serial.SerialException:
            self._handle_disconnection()

    def _on_disconnect(self):
        """Handle Disconnect button click"""
        if self.programmer:
            try:
                result = self.programmer.programmer_communicate(HVPPCommand.END, "")
                self._handle_programmer_response(
                    result,
                    _("✓ HVPP mode has ended successfully"),
                    error_context=_("end HVPP mode"),
                    use_toast=True
                )
            except serial.SerialException:
                # Connection already lost, no need to show error
                pass

            # Update to disconnected state (includes menu, fields clearing, and buttons)
            self._update_connection_state(False)

    def _on_read_fuses(self):
        """Handle Read Fuses button click"""
        if not self.programmer:
            messagebox.showwarning(_("Warning"), _("Please connect to the programmer first."))
            return

        try:
            result = self.programmer.programmer_communicate(HVPPCommand.READ_FUSES, "")
            if DEBUG_PRINT:
                print(f"DEBUG _on_read_fuses: raw result = '{result}' (length: {len(result)})")

            fuses = result.split(' ')
            if DEBUG_PRINT:
                print(f"DEBUG _on_read_fuses: split fuses = {fuses} (count: {len(fuses)})")
            if len(fuses) >= 4:
                self.lfuse_entry.delete(0, tk.END)
                self.lfuse_entry.insert(0, fuses[0])

                self.hfuse_entry.delete(0, tk.END)
                self.hfuse_entry.insert(0, fuses[1])

                self.efuse_entry.delete(0, tk.END)
                self.efuse_entry.insert(0, fuses[2])

                self.lock_entry.delete(0, tk.END)
                self.lock_entry.insert(0, fuses[3])
                if DEBUG_PRINT:
                    print("DEBUG _on_read_fuses: data displayed in fields")
            else:
                messagebox.showerror(_("Error"), _("Invalid response format. Received: '{result}' ({count} elements instead of 4)", result=result, count=len(fuses)))
        except serial.SerialException:
            self._handle_disconnection()

    def _on_read_calibration(self):
        """Handle Read Calibration Byte button click"""
        if not self.programmer:
            messagebox.showwarning(_("Warning"), _("Please connect to the programmer first."))
            return

        try:
            result = self.programmer.programmer_communicate(HVPPCommand.READ_CALIBRATION_BYTE, "")
            self.calibration_entry.delete(0, tk.END)
            self.calibration_entry.insert(0, result)
        except serial.SerialException:
            self._handle_disconnection()

    def _on_write_lfuse(self):
        """Handle Write Low Fuse button click"""
        if not self.programmer:
            messagebox.showwarning(_("Warning"), _("Please connect to the programmer first."))
            return

        lfuse = self.lfuse_entry.get()
        if not lfuse:
            messagebox.showerror(_("Error"), _("Low fuse cannot be empty."))
            return

        try:
            result = self.programmer.programmer_communicate(HVPPCommand.WRITE_LFUSE, lfuse)

            self._handle_programmer_response(
                result,
                _("Low fuse has been saved successfully."),
                error_context=_("write low fuse")
            )
        except serial.SerialException:
            self._handle_disconnection()

    def _on_write_hfuse(self):
        """Handle Write High Fuse button click"""
        if not self.programmer:
            messagebox.showwarning(_("Warning"), _("Please connect to the programmer first."))
            return

        hfuse = self.hfuse_entry.get()
        if not hfuse:
            messagebox.showerror(_("Error"), _("High fuse cannot be empty."))
            return

        try:
            result = self.programmer.programmer_communicate(HVPPCommand.WRITE_HFUSE, hfuse)

            self._handle_programmer_response(
                result,
                _("High fuse has been saved successfully."),
                error_context=_("write high fuse")
            )
        except serial.SerialException:
            self._handle_disconnection()

    def _on_write_efuse(self):
        """Handle Write Extended Fuse button click"""
        if not self.programmer:
            messagebox.showwarning(_("Warning"), _("Please connect to the programmer first."))
            return

        efuse = self.efuse_entry.get()
        if not efuse:
            messagebox.showerror(_("Error"), _("Extended fuse cannot be empty."))
            return

        try:
            result = self.programmer.programmer_communicate(HVPPCommand.WRITE_EXT_FUSE, efuse)

            self._handle_programmer_response(
                result,
                _("Extended fuse has been saved successfully."),
                error_context=_("write extended fuse")
            )
        except serial.SerialException:
            self._handle_disconnection()

    def _on_erase_chip(self):
        """Handle Erase Chip button click"""
        if not self.programmer:
            messagebox.showwarning(_("Warning"), _("Please connect to the programmer first."))
            return

        try:
            result = self.programmer.programmer_communicate(HVPPCommand.CHIP_ERASE, "")

            self._handle_programmer_response(
                result,
                _("Chip has been erased successfully."),
                error_context=_("erase chip")
            )
        except serial.SerialException:
            self._handle_disconnection()

    def _on_write_lock(self):
        """Handle Write Lock Byte button click"""
        if not self.programmer:
            messagebox.showwarning(_("Warning"), _("Please connect to the programmer first."))
            return

        try:
            result = self.programmer.programmer_communicate(HVPPCommand.WRITE_LOCK_BYTE, "")

            self._handle_programmer_response(
                result,
                _("Lock byte has been saved successfully."),
                error_context=_("write lock byte")
            )
        except serial.SerialException:
            self._handle_disconnection()

    def _on_log_programmer(self):
        """Handle Programmer Log menu option"""
        if not self.programmer:
            return

        try:
            # Send LOG command (97) with timeout
            result = self.programmer.programmer_communicate(HVPPCommand.LOG, "")

            # Remove only trailing newline
            result = result.rstrip('\r\n')

            # Create custom window to display log
            log_window = tk.Toplevel(self.root)
            log_window.title(_("Programmer Log"))
            log_window.geometry("600x400")

            # Text widget to display log with line breaks
            text_widget = tk.Text(log_window, wrap=tk.WORD, padx=10, pady=10)
            text_widget.pack(expand=True, fill=tk.BOTH)

            # Insert text
            text_widget.insert("1.0", result if result else _("No log received"))
            text_widget.config(state=tk.DISABLED)  # Read only

            # OK button to close
            ok_btn = ttk.Button(log_window, text=_("OK"), command=log_window.destroy)
            ok_btn.pack(pady=5)

        except serial.SerialException:
            self._handle_disconnection()
        except Exception as e:
            messagebox.showerror(_("Error"), _("Error reading log: {error}", error=str(e)))

    def _set_busy(self, busy: bool):
        """Set busy cursor during long operations"""
        cursor = "watch" if busy else ""
        try:
            self.root.config(cursor=cursor)
            self.root.update_idletasks()
        except tk.TclError:
            cursor = "wait" if busy else ""
            try:
                self.root.config(cursor=cursor)
                self.root.update_idletasks()
            except tk.TclError:
                pass

    def _update_progress(self, label: str, current: int, total: int):
        """Update progress bar and label"""
        if total <= 0:
            return
        self.progress_bar["maximum"] = total
        self.progress_bar["value"] = current
        self.progress_label.config(text=f"{current}/{total}")
        self.root.update_idletasks()

    def _start_memory_operation(
        self,
        label: str,
        command: str,
        success_message: str,
        hvpp_command: HVPPCommand,
    ):
        """Start memory operation in a background thread.

        Args:
            label: Operation label to display
            command: Command string to send
            success_message: Message on success
            hvpp_command: HVPP command type
        """
        if self._operation_thread and self._operation_thread.is_alive():
            return

        self._busy = True
        self._stop_event.clear()
        self._clear_progress()
        self.operation_label.config(text=label)
        self._set_busy(True)
        self._set_controls_busy(True)

        def progress_cb(current: int, total: int):
            self.root.after(0, self._update_progress, label, current, total)

        def finish(result: Optional[str], error: Optional[Exception]):
            self._set_busy(False)
            self._set_controls_busy(False)
            self._busy = False

            if error:
                # Check if it's a serial disconnection
                if isinstance(error, serial.SerialException):
                    self._handle_disconnection()
                    self._clear_progress()
                    return

                if str(error) != "Operation stopped":
                    # Clear input buffer for any error (except operation stopped which already cleared it)
                    if self.programmer:
                        self.programmer._clear_input_buffer()

                    # Check if error message is a firmware response (starts with "0" or "1")
                    error_msg = str(error)
                    if isinstance(error, WriteVerificationError):
                        messagebox.showwarning(_("Warning"), error_msg)
                    elif error_msg and (error_msg.startswith("0") or error_msg.startswith("1")):
                        # Parse as firmware response
                        self._handle_programmer_response(
                            error_msg,
                            success_message,
                            error_context=label,
                            success_title=_("Success"),
                            generic_error=_("{operation} failed.", operation=label)
                        )
                    else:
                        messagebox.showerror(_("Error"), _("{operation} failed: {error}", operation=label, error=error_msg))
                self._clear_progress()
                return

            self._handle_programmer_response(
                result,
                success_message,
                error_context=label,
                success_title=_("Success"),
                generic_error=_("{operation} failed.", operation=label)
            )
            self._clear_progress()

        def worker():
            try:
                result = self.programmer.programmer_communicate(
                    hvpp_command,
                    command,
                    progress_callback=progress_cb,
                    stop_event=self._stop_event,
                )
                self.root.after(0, finish, result, None)
            except Exception as exc:
                self.root.after(0, finish, None, exc)

        self._operation_thread = threading.Thread(target=worker, daemon=True)
        self._operation_thread.start()

    def _on_stop(self):
        """Handle Stop button click"""
        if self._busy:
            self.operation_label.config(text=_("Stopping..."))
            self.stop_btn.config(state="disabled")
            self._stop_event.set()

    def _on_read_flash(self):
        """Handle Read Flash Memory button click"""
        if not self.programmer:
            messagebox.showwarning(_("Warning"), _("Please connect to the programmer first."))
            return

        # Ask user for output file
        filename = filedialog.asksaveasfilename(
            title=_("Save Flash Memory"),
            defaultextension=".hex",
            filetypes=[(_("Intel HEX files"), "*.hex"), (_("All files"), "*.*")]
        )

        if not filename:
            return  # User cancelled

        # Calculate total pages for Flash
        page_size = self.programmer.chip_props["flash_page_size"]
        total_size = self.programmer.chip_props["flash_total_size"]
        total_pages = total_size // (page_size * 2)

        # Ask user for number of pages to read
        num_pages = PageCountDialog(self.root, total_pages).result

        if num_pages is None:
            return  # User cancelled

        self._start_memory_operation(
            label=_("Read Flash"),
            command=f"flash:{filename}:{num_pages}",
            success_message=_("{memory} memory successfully read and saved to:\n{filename}", memory="Flash", filename=filename),
            hvpp_command=HVPPCommand.READ_MEMORY,
        )

    def _on_read_eeprom(self):
        """Handle Read EEPROM Memory button click"""
        if not self.programmer:
            messagebox.showwarning(_("Warning"), _("Please connect to the programmer first."))
            return

        # Ask user for output file
        filename = filedialog.asksaveasfilename(
            title=_("Save EEPROM Memory"),
            defaultextension=".hex",
            filetypes=[(_("Intel HEX files"), "*.hex"), (_("All files"), "*.*")]
        )

        if not filename:
            return  # User cancelled

        # Calculate total pages for EEPROM
        page_size = self.programmer.chip_props["eeprom_page_size"]
        total_size = self.programmer.chip_props["eeprom_total_size"]
        total_pages = total_size // page_size

        # Ask user for number of pages to read
        num_pages = PageCountDialog(self.root, total_pages).result

        if num_pages is None:
            return  # User cancelled

        self._start_memory_operation(
            label=_("Read EEPROM"),
            command=f"eeprom:{filename}:{num_pages}",
            success_message=_("{memory} memory successfully read and saved to:\n{filename}", memory="EEPROM", filename=filename),
            hvpp_command=HVPPCommand.READ_MEMORY,
        )

    def _on_write_flash(self):
        """Handle Write Flash Memory button click"""
        if not self.programmer:
            messagebox.showwarning(_("Warning"), _("Please connect to the programmer first."))
            return

        filename = filedialog.askopenfilename(
            title=_("Open Flash Memory HEX"),
            filetypes=[(_("Intel HEX files"), "*.hex"), (_("All files"), "*.*")]
        )

        if not filename:
            return

        self._start_memory_operation(
            label=_("Write Flash"),
            command=f"flash:{filename}",
            success_message=_("{memory} memory write and verification successful!", memory="Flash"),
            hvpp_command=(
                HVPPCommand.ERASE_WRITE_VERIFY_MEMORY
                if self.auto_erase_var.get()
                else HVPPCommand.WRITE_VERIFY_MEMORY
            ),
        )

    def _on_write_eeprom(self):
        """Handle Write EEPROM Memory button click"""
        if not self.programmer:
            messagebox.showwarning(_("Warning"), _("Please connect to the programmer first."))
            return

        filename = filedialog.askopenfilename(
            title=_("Open EEPROM Memory HEX"),
            filetypes=[(_("Intel HEX files"), "*.hex"), (_("All files"), "*.*")]
        )

        if not filename:
            return

        self._start_memory_operation(
            label=_("Write EEPROM"),
            command=f"eeprom:{filename}",
            success_message=_("{memory} memory write and verification successful!", memory="EEPROM"),
            hvpp_command=HVPPCommand.WRITE_VERIFY_MEMORY,
        )

    def _on_verify_flash(self):
        """Handle Verify Flash Memory button click"""
        if not self.programmer:
            messagebox.showwarning(_("Warning"), _("Please connect to the programmer first."))
            return

        filename = filedialog.askopenfilename(
            title=_("Open Flash Memory HEX for Verification"),
            filetypes=[(_("Intel HEX files"), "*.hex"), (_("All files"), "*.*")]
        )

        if not filename:
            return

        self._start_memory_operation(
            label=_("Verify {memory}", memory="Flash"),
            command=f"flash:{filename}",
            success_message=_("{memory} memory verification successful!\n{filename}", memory="Flash", filename=filename),
            hvpp_command=HVPPCommand.VERIFY_MEMORY,
        )

    def _on_verify_eeprom(self):
        """Handle Verify EEPROM Memory button click"""
        if not self.programmer:
            messagebox.showwarning(_("Warning"), _("Please connect to the programmer first."))
            return

        filename = filedialog.askopenfilename(
            title=_("Open EEPROM Memory HEX for Verification"),
            filetypes=[(_("Intel HEX files"), "*.hex"), (_("All files"), "*.*")]
        )

        if not filename:
            return

        self._start_memory_operation(
            label=_("Verify {memory}", memory="EEPROM"),
            command=f"eeprom:{filename}",
            success_message=_("{memory} memory verification successful!\n{filename}", memory="EEPROM", filename=filename),
            hvpp_command=HVPPCommand.VERIFY_MEMORY,
        )

    def _on_exit(self):
        """Handle Exit button click"""
        if self.programmer:
            try:
                self.programmer.programmer_communicate(HVPPCommand.END, "")
            except serial.SerialException:
                pass  # Ignore disconnection on exit
        self.root.quit()

    def _on_about(self):
        """Handle About menu option"""
        # Create an About window
        about_window = tk.Toplevel(self.root)
        about_window.title(_("About"))
        about_window.resizable(False, False)

        # Title
        title_label = tk.Label(about_window, text="AVR HVPP Configurator GUI",
                              font=("Arial", 16, "bold"), pady=10)
        title_label.pack()

        # Software version
        version_label = tk.Label(about_window, text=_("Version {version} (Python Edition)", version=APP_VERSION),
                                font=("Arial", 10))
        version_label.pack()

        # Separator
        separator = ttk.Separator(about_window, orient="horizontal")
        separator.pack(fill="x", padx=20, pady=10)

        # Firmware information when connected
        if self.programmer and hasattr(self.programmer, 'firmware_info') and self.programmer.firmware_info:
            firmware_frame = tk.Frame(about_window)
            firmware_frame.pack(pady=10)

            fw_title = tk.Label(firmware_frame, text=_("Programmer firmware:"),
                               font=("Arial", 10, "bold"))
            fw_title.pack()

            fw_info = tk.Label(firmware_frame, text=self.programmer.firmware_info,
                              font=("Arial", 9))
            fw_info.pack(pady=5)
        else:
            status_label = tk.Label(about_window, text=_("Programmer not connected"),
                                   font=("Arial", 9, "italic"), fg="gray")
            status_label.pack(pady=10)

        # Credits
        credits_frame = tk.Frame(about_window)
        credits_frame.pack(pady=10)

        credit1 = tk.Label(credits_frame, text=_("Original C# version: Shichang Zhuo"),
                          font=("Arial", 8))
        credit1.pack()

        credit2 = tk.Label(credits_frame, text=_("Ported to Python by Thierry (2025)"),
                          font=("Arial", 8))
        credit2.pack()

        # OK button
        ok_btn = ttk.Button(about_window, text=_("OK"), command=about_window.destroy)
        ok_btn.pack(pady=10)

    def _on_closing(self):
        """Handle window close event"""
        if self.programmer:
            try:
                self.programmer.programmer_communicate(HVPPCommand.END, "")
            except serial.SerialException:
                pass  # Ignore disconnection on close
        self.root.destroy()


def main():
    """Main entry point"""
    root = tk.Tk(className="HVPP Configurator")
    app = HVPPConfiguratorGUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()
