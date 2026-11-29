#!/usr/bin/env python3
import sys
import os
import shutil
import subprocess
import json
import socket
import threading
import argparse
from dataclasses import dataclass, asdict

from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, 
    QLabel, QPushButton, QDialog, QFormLayout, 
    QLineEdit, QSpinBox, QMessageBox, QInputDialog, QFrame, QGroupBox,
    QSizePolicy, QComboBox, QCheckBox
)
from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QObject
from PyQt6.QtGui import QFont, QGuiApplication

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SOUNDS_DIR = os.path.join(BASE_DIR, "sounds")

class SoundManager:
    """Robust audio player: preloads pygame sounds, falls back to native PipeWire/ffplay if needed."""
    def __init__(self):
        self.pygame_ok = False
        self.sounds = {}
        self.pw_play = shutil.which("pw-play")
        self.ffplay = shutil.which("ffplay")
        
        try:
            import pygame
            if not pygame.mixer.get_init():
                pygame.mixer.init(frequency=44100, size=-16, channels=2, buffer=1024)
            self.pygame_ok = True
            for fname in ["sound_click.wav", "sound_kick.mp3", "bronze_bell.ogg", "sound_horn.ogg"]:
                fpath = os.path.join(SOUNDS_DIR, fname)
                if os.path.exists(fpath):
                    try:
                        self.sounds[fname] = pygame.mixer.Sound(fpath)
                    except Exception as e:
                        print(f"[SoundManager] Preload notice for {fname}: {e}")
        except Exception as e:
            print(f"[SoundManager] pygame.mixer unavailable: {e}")
            self.pygame_ok = False

    def play(self, filename):
        # 1. Preloaded pygame sound
        if self.pygame_ok and filename in self.sounds:
            try:
                self.sounds[filename].play()
                return
            except Exception as e:
                print(f"[SoundManager] pygame play error: {e}")
                
        fpath = os.path.join(SOUNDS_DIR, filename)
        if not os.path.exists(fpath):
            print(f"[SoundManager] Sound not found: {fpath}")
            return
            
        # 2. On-demand pygame sound
        if self.pygame_ok:
            try:
                import pygame
                snd = pygame.mixer.Sound(fpath)
                snd.play()
                return
            except Exception:
                pass
                
        # 3. Native PipeWire player (pw-play)
        if self.pw_play:
            try:
                subprocess.Popen([self.pw_play, fpath], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
            except Exception as e:
                print(f"[SoundManager] pw-play error: {e}")

        # 4. ffplay fallback
        if self.ffplay:
            try:
                subprocess.Popen([self.ffplay, "-nodisp", "-autoexit", "-loglevel", "quiet", fpath],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
            except Exception as e:
                print(f"[SoundManager] ffplay error: {e}")

_sound_mgr = SoundManager()

def play_sound(filename):
    _sound_mgr.play(filename)

APP_STYLE = """
QMainWindow { background-color: #111113; color: #ffffff; font-family: 'Arial'; }
QWidget { font-family: 'Arial'; }
QPushButton { border-radius: 6px; padding: 6px 12px; font-weight: bold; background-color: #444; border: 1px solid #555; color: #ffffff; }
QPushButton:hover { background-color: #555; }
QPushButton:pressed { background-color: #333; }
QLabel { color: #ffffff; background: transparent; }
"""

@dataclass
class GameState:
    red_name: str = "RED PLAYER"
    blue_name: str = "BLUE PLAYER"
    red_score: int = 0
    blue_score: int = 0
    red_gam_jeom: int = 0
    blue_gam_jeom: int = 0
    red_round_wins: int = 0
    blue_round_wins: int = 0
    current_round: int = 1
    total_rounds: int = 3
    round_duration: int = 120
    timer_seconds: int = 120
    bout: int = 1
    court: str = "A"

class NetworkSignals(QObject):
    score_update = pyqtSignal(dict)
    client_connected = pyqtSignal(str)
    client_disconnected = pyqtSignal(str)
    message_received = pyqtSignal(str)

class ServerThread(threading.Thread):
    def __init__(self, port, signals, state):
        super().__init__()
        self.port = port
        self.signals = signals
        self.state = state
        self.running = True
        self.server_socket = None
        self.clients = []
        self.daemon = True

    def run(self):
        self.server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            self.server_socket.bind(('0.0.0.0', self.port))
            self.server_socket.listen(5)
        except Exception:
            return

        while self.running:
            try:
                self.server_socket.settimeout(1.0)
                client_sock, addr = self.server_socket.accept()
                self.clients.append(client_sock)
                try:
                    init_state = json.dumps(asdict(self.state)) + "\n"
                    client_sock.sendall(init_state.encode('utf-8'))
                except Exception:
                    pass
                self.signals.client_connected.emit(f"{addr[0]}:{addr[1]}")
                threading.Thread(target=self.handle_client, args=(client_sock, addr), daemon=True).start()
            except socket.timeout:
                continue
            except Exception:
                break

    def handle_client(self, client_sock, addr):
        buffer = ""
        while self.running:
            try:
                data = client_sock.recv(1024).decode('utf-8')
                if not data:
                    break
                buffer += data
                while '\n' in buffer:
                    line, buffer = buffer.split('\n', 1)
                    line = line.strip()
                    if line:
                        self.process_message(line)
            except Exception:
                break
        if client_sock in self.clients:
            self.clients.remove(client_sock)
        self.signals.client_disconnected.emit(f"{addr[0]}:{addr[1]}")
        client_sock.close()

    def process_message(self, msg):
        self.signals.message_received.emit(msg)
        update_needed = False
        
        try:
            data = json.loads(msg)
            if data.get("type") == "hit":
                team = data.get("team")
                zone = data.get("zone")
                pts = 3 if zone == "HEAD" else (1 if zone == "PUNCH" else 2)
                if team == "RED":
                    self.state.red_score += pts
                    update_needed = True
                elif team == "BLUE":
                    self.state.blue_score += pts
                    update_needed = True
        except json.JSONDecodeError:
            if msg in ["RCN_received", "RI1", "RO1", "RU1"]:
                self.state.red_score += 2  # Chest guard = 2 pts
                update_needed = True
            elif msg in ["RHN_received"]:
                self.state.red_score += 3  # Head = 3 pts
                update_needed = True
            elif msg in ["BCN_received", "BI1", "BO1"]:
                self.state.blue_score += 2  # Chest guard = 2 pts
                update_needed = True
            elif msg in ["BHN_received"]:
                self.state.blue_score += 3  # Head = 3 pts
                update_needed = True

        if update_needed:
            self.signals.score_update.emit(asdict(self.state))
            self.broadcast_state(event="score")
            play_sound("sound_kick.mp3")

    def broadcast_state(self, event=None, extra=None):
        state_dict = asdict(self.state)
        if event:
            state_dict["event"] = event
        if extra:
            state_dict.update(extra)
        state_json = json.dumps(state_dict) + "\n"
        for client in self.clients:
            try:
                client.sendall(state_json.encode('utf-8'))
            except Exception:
                pass

    def stop(self):
        self.running = False
        if self.server_socket:
            self.server_socket.close()

class SettingsDialog(QDialog):
    def __init__(self, state, port, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.parent_window = parent
        self.setStyleSheet("""
            QDialog { background-color: #222222; color: #ffffff; }
            QLabel { color: #ffffff; font-size: 11pt; }
            QLineEdit, QSpinBox { background-color: #333333; color: #ffffff; border: 1px solid #555555; padding: 4px; font-size: 11pt; }
            QGroupBox { color: #aaaaaa; font-weight: bold; border: 1px solid #444444; border-radius: 6px; margin-top: 12px; padding-top: 14px; }
            QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; }
        """)
        
        layout = QFormLayout()
        
        self.red_name_edit = QLineEdit(state.red_name)
        self.blue_name_edit = QLineEdit(state.blue_name)
        self.bout_spin = QSpinBox()
        self.bout_spin.setRange(1, 999)
        self.bout_spin.setValue(state.bout)
        self.court_edit = QLineEdit(state.court)
        self.round_dur_spin = QSpinBox()
        self.round_dur_spin.setRange(10, 3600)
        self.round_dur_spin.setValue(state.round_duration)
        self.total_rounds_spin = QSpinBox()
        self.total_rounds_spin.setRange(1, 10)
        self.total_rounds_spin.setValue(state.total_rounds)
        self.port_spin = QSpinBox()
        self.port_spin.setRange(1024, 65535)
        self.port_spin.setValue(port)
        
        layout.addRow("Red Player Name:", self.red_name_edit)
        layout.addRow("Blue Player Name:", self.blue_name_edit)
        layout.addRow("Bout Number:", self.bout_spin)
        layout.addRow("Court:", self.court_edit)
        layout.addRow("Round Duration (s):", self.round_dur_spin)
        layout.addRow("Total Rounds:", self.total_rounds_spin)
        layout.addRow("Server Port:", self.port_spin)

        # Sound test box
        sound_box = QGroupBox("Audio Test")
        sound_layout = QHBoxLayout()
        btn_bell = QPushButton("🔔 Bell")
        btn_bell.clicked.connect(lambda: play_sound("bronze_bell.ogg"))
        btn_kick = QPushButton("🥊 Kick")
        btn_kick.clicked.connect(lambda: play_sound("sound_kick.mp3"))
        btn_horn = QPushButton("📯 Horn")
        btn_horn.clicked.connect(lambda: play_sound("sound_horn.ogg"))
        btn_click = QPushButton("🔘 Click")
        btn_click.clicked.connect(lambda: play_sound("sound_click.wav"))
        for b in [btn_bell, btn_kick, btn_horn, btn_click]:
            b.setStyleSheet("background-color: #2b3a4a; color: white; padding: 6px 10px; font-weight: bold; border-radius: 4px;")
            sound_layout.addWidget(b)
        sound_box.setLayout(sound_layout)

        # Display & HDMI controls
        disp_box = QGroupBox("🖥 Display & HDMI Output")
        disp_box.setStyleSheet("QGroupBox { font-weight: bold; border: 1px solid #555; border-radius: 6px; margin-top: 10px; padding-top: 10px; }")
        disp_layout = QVBoxLayout()
        
        screens = QGuiApplication.screens()
        screens_row = QHBoxLayout()
        screens_row.addWidget(QLabel("Target Display:"))
        self.screen_combo = QComboBox()
        self.screen_combo.setStyleSheet("background: #333; color: white; padding: 4px; border-radius: 4px;")
        for i, s in enumerate(screens):
            g = s.geometry()
            self.screen_combo.addItem(f"Screen {i}: {s.name()} ({g.width()}x{g.height()})", i)
        screens_row.addWidget(self.screen_combo)
        
        btn_move_screen = QPushButton("Move Window")
        btn_move_screen.setStyleSheet("background-color: #2b4a55; color: white; padding: 6px 12px; font-weight: bold; border-radius: 4px;")
        btn_move_screen.clicked.connect(self.move_to_selected_screen)
        screens_row.addWidget(btn_move_screen)
        disp_layout.addLayout(screens_row)
        
        hdmi_row = QHBoxLayout()
        btn_cast_hdmi = QPushButton("🖥 Toggle Spectator Display on HDMI (F10)")
        btn_cast_hdmi.setStyleSheet("background-color: #00695c; color: white; padding: 8px 12px; font-weight: bold; border-radius: 4px;")
        btn_cast_hdmi.clicked.connect(self.cast_hdmi)
        hdmi_row.addWidget(btn_cast_hdmi)
        disp_layout.addLayout(hdmi_row)

        auto_cast_val = getattr(self.parent_window, 'auto_cast', True) if self.parent_window else True
        self.auto_cast_cb = QCheckBox("⚡ Automatically detect HDMI & cast spectator scoreboard to TV")
        self.auto_cast_cb.setChecked(auto_cast_val)
        self.auto_cast_cb.setStyleSheet("color: #80cbc4; font-weight: bold; font-size: 10pt; padding: 4px 0px;")
        disp_layout.addWidget(self.auto_cast_cb)
        
        disp_box.setLayout(disp_layout)

        # Window controls
        screen_layout = QHBoxLayout()
        btn_toggle_fs = QPushButton("⛶ Toggle Fullscreen / Windowed (F11)")
        btn_toggle_fs.setStyleSheet("background-color: #3d3d3d; color: white; padding: 6px; font-weight: bold; border-radius: 4px;")
        btn_toggle_fs.clicked.connect(self.toggle_fullscreen)
        screen_layout.addWidget(btn_toggle_fs)
        
        btn_layout = QHBoxLayout()
        apply_btn = QPushButton("💾 Apply Settings")
        apply_btn.setStyleSheet("background-color: #1e7e34; color: white; font-weight: bold; padding: 8px 16px; border-radius: 4px;")
        apply_btn.clicked.connect(self.accept)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.setStyleSheet("background-color: #555555; color: white; padding: 8px 16px; border-radius: 4px;")
        cancel_btn.clicked.connect(self.reject)
        
        btn_layout.addWidget(apply_btn)
        btn_layout.addWidget(cancel_btn)

        # Quit application button
        quit_app_btn = QPushButton("✕ Quit / Close Application")
        quit_app_btn.setStyleSheet("background-color: #b00020; color: white; font-weight: bold; font-size: 12pt; height: 38px; border-radius: 6px;")
        quit_app_btn.clicked.connect(self.quit_app)
        
        main_layout = QVBoxLayout()
        main_layout.addLayout(layout)
        main_layout.addWidget(sound_box)
        main_layout.addWidget(disp_box)
        main_layout.addLayout(screen_layout)
        main_layout.addSpacing(10)
        main_layout.addLayout(btn_layout)
        main_layout.addSpacing(8)
        main_layout.addWidget(quit_app_btn)
        self.setLayout(main_layout)

    def move_to_selected_screen(self):
        idx = self.screen_combo.currentData()
        if self.parent_window and idx is not None:
            self.parent_window.move_to_screen(idx)

    def cast_hdmi(self):
        if self.parent_window:
            self.parent_window.toggle_hdmi_spectator()

    def toggle_fullscreen(self):
        if self.parent_window:
            if self.parent_window.isFullScreen():
                self.parent_window.showNormal()
            else:
                self.parent_window.showFullScreen()

    def quit_app(self):
        play_sound("sound_click.wav")
        reply = QMessageBox.question(
            self, "Quit Application",
            "Are you sure you want to close the scoreboard application?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.reject()
            if self.parent_window:
                self.parent_window.close()
            else:
                QApplication.instance().quit()

    def get_values(self):
        return {
            "red_name": self.red_name_edit.text(),
            "blue_name": self.blue_name_edit.text(),
            "bout": self.bout_spin.value(),
            "court": self.court_edit.text(),
            "round_duration": self.round_dur_spin.value(),
            "total_rounds": self.total_rounds_spin.value(),
            "port": self.port_spin.value(),
            "auto_cast": self.auto_cast_cb.isChecked()
        }

class ColoredPanel(QFrame):
    _counter = 0
    def __init__(self, color_style, parent=None, border_color="rgba(255, 255, 255, 0.1)", border_radius=20, orientation='vertical'):
        super().__init__(parent)
        ColoredPanel._counter += 1
        obj_name = f"cpanel_{ColoredPanel._counter}"
        self.setObjectName(obj_name)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            QFrame#{obj_name} {{
                background: {color_style};
                border-radius: {border_radius}px;
                border: 1.5px solid {border_color};
            }}
        """)
        if orientation == 'horizontal':
            self.layout = QHBoxLayout()
            self.layout.setContentsMargins(14, 14, 14, 14)
            self.layout.setSpacing(10)
        else:
            self.layout = QVBoxLayout()
            self.layout.setContentsMargins(16, 20, 16, 20)
            self.layout.setSpacing(10)
        self.setLayout(self.layout)

class DockTray(QFrame):
    """Floating dock tray inspired by Pantheon / Plank dock on NixOS."""
    _counter = 0
    def __init__(self, theme_color='red', parent=None):
        super().__init__(parent)
        DockTray._counter += 1
        obj_name = f"docktray_{DockTray._counter}"
        self.setObjectName(obj_name)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        
        if theme_color == 'red':
            bg = "rgba(20, 0, 0, 0.42)"
            border = "rgba(255, 255, 255, 0.28)"
        else:
            bg = "rgba(0, 10, 30, 0.42)"
            border = "rgba(255, 255, 255, 0.28)"
            
        self.setStyleSheet(f"""
            QFrame#{obj_name} {{
                background: {bg};
                border: 1.5px solid {border};
                border-radius: 24px;
            }}
        """)
        self.setFixedWidth(86)
        self.layout = QVBoxLayout()
        self.layout.setContentsMargins(6, 10, 6, 10)
        self.layout.setSpacing(8)
        self.setLayout(self.layout)


def check_hdmi_sysfs():
    """Check Linux sysfs DRM subsystem for connected HDMI outputs."""
    try:
        drm_path = "/sys/class/drm"
        if os.path.exists(drm_path):
            for entry in os.listdir(drm_path):
                if "HDMI" in entry.upper():
                    status_file = os.path.join(drm_path, entry, "status")
                    if os.path.exists(status_file):
                        with open(status_file, "r") as f:
                            if f.read().strip().lower() == "connected":
                                return True
    except Exception:
        pass
    return False


class SpectatorWindow(QMainWindow):
    """Full-screen clean spectator scoreboard for external HDMI TV / projector."""
    def __init__(self, state, parent_main=None):
        super().__init__()
        self.state = state
        self.parent_main = parent_main
        self.setWindowTitle("Taekwondo Scoreboard - Spectator Display (HDMI)")
        self.setStyleSheet(APP_STYLE)
        
        main_widget = QWidget()
        main_layout = QHBoxLayout(main_widget)
        main_layout.setContentsMargins(10, 10, 10, 10)
        main_layout.setSpacing(10)
        
        # RED SPECTATOR SECTOR
        self.red_panel = ColoredPanel(
            "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #c62828, stop:1 #8e0000)",
            border_color="rgba(255, 160, 160, 0.5)",
            border_radius=22,
            orientation='vertical'
        )
        self.red_name_lbl = QLabel(self.state.red_name)
        self.red_name_lbl.setFont(QFont("Arial", 46, QFont.Weight.Bold))
        self.red_name_lbl.setStyleSheet("color: #ffffff; background: transparent;")
        self.red_name_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        
        self.red_score_lbl = QLabel("0")
        self.red_score_lbl.setFont(QFont("Arial", 180, QFont.Weight.Bold))
        self.red_score_lbl.setStyleSheet("color: #ffffff; background: transparent;")
        self.red_score_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        
        self.red_gam_lbl = QLabel("GAM: 0")
        self.red_gam_lbl.setFont(QFont("Arial", 32, QFont.Weight.Bold))
        self.red_gam_lbl.setStyleSheet("color: #ffcc00; background: transparent;")
        self.red_gam_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        
        self.red_wins_lbl = QLabel("○ ○ ○")
        self.red_wins_lbl.setFont(QFont("Arial", 46))
        self.red_wins_lbl.setStyleSheet("color: #ffffff; background: transparent;")
        self.red_wins_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        
        self.red_panel.layout.addWidget(self.red_name_lbl)
        self.red_panel.layout.addStretch()
        self.red_panel.layout.addWidget(self.red_score_lbl)
        self.red_panel.layout.addStretch()
        self.red_panel.layout.addWidget(self.red_gam_lbl)
        self.red_panel.layout.addWidget(self.red_wins_lbl)
        
        # CENTER SPECTATOR PANEL
        self.center_panel = ColoredPanel(
            "#ffffff",
            border_color="rgba(0, 0, 0, 0.15)",
            border_radius=22,
            orientation='vertical'
        )
        self.round_lbl = QLabel("ROUND 1 / 3")
        self.round_lbl.setFont(QFont("Arial", 34, QFont.Weight.Bold))
        self.round_lbl.setStyleSheet("color: #111111; background: transparent;")
        self.round_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        
        self.bout_court_lbl = QLabel("BOUT: 01  |  COURT: A")
        self.bout_court_lbl.setFont(QFont("Arial", 22, QFont.Weight.Bold))
        self.bout_court_lbl.setStyleSheet("color: #444444; background: transparent;")
        self.bout_court_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        
        self.timer_lbl = QLabel("2:00")
        self.timer_lbl.setFont(QFont("Monospace", 100, QFont.Weight.Bold))
        self.timer_lbl.setStyleSheet("color: #111111; background: transparent;")
        self.timer_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        
        self.video_review_lbl = QLabel("")
        self.video_review_lbl.setFont(QFont("Arial", 30, QFont.Weight.Bold))
        self.video_review_lbl.setStyleSheet("color: #d84315; font-weight: bold; background: #fff3e0; border-radius: 8px; padding: 6px;")
        self.video_review_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.video_review_lbl.setVisible(False)
        
        self.center_panel.layout.addWidget(self.round_lbl)
        self.center_panel.layout.addWidget(self.bout_court_lbl)
        self.center_panel.layout.addStretch()
        self.center_panel.layout.addWidget(self.video_review_lbl)
        self.center_panel.layout.addWidget(self.timer_lbl)
        self.center_panel.layout.addStretch()
        
        # BLUE SPECTATOR SECTOR
        self.blue_panel = ColoredPanel(
            "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #1565c0, stop:1 #0c438b)",
            border_color="rgba(160, 205, 255, 0.5)",
            border_radius=22,
            orientation='vertical'
        )
        self.blue_name_lbl = QLabel(self.state.blue_name)
        self.blue_name_lbl.setFont(QFont("Arial", 46, QFont.Weight.Bold))
        self.blue_name_lbl.setStyleSheet("color: #ffffff; background: transparent;")
        self.blue_name_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        
        self.blue_score_lbl = QLabel("0")
        self.blue_score_lbl.setFont(QFont("Arial", 180, QFont.Weight.Bold))
        self.blue_score_lbl.setStyleSheet("color: #ffffff; background: transparent;")
        self.blue_score_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        
        self.blue_gam_lbl = QLabel("GAM: 0")
        self.blue_gam_lbl.setFont(QFont("Arial", 32, QFont.Weight.Bold))
        self.blue_gam_lbl.setStyleSheet("color: #ffcc00; background: transparent;")
        self.blue_gam_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        
        self.blue_wins_lbl = QLabel("○ ○ ○")
        self.blue_wins_lbl.setFont(QFont("Arial", 46))
        self.blue_wins_lbl.setStyleSheet("color: #ffffff; background: transparent;")
        self.blue_wins_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        
        self.blue_panel.layout.addWidget(self.blue_name_lbl)
        self.blue_panel.layout.addStretch()
        self.blue_panel.layout.addWidget(self.blue_score_lbl)
        self.blue_panel.layout.addStretch()
        self.blue_panel.layout.addWidget(self.blue_gam_lbl)
        self.blue_panel.layout.addWidget(self.blue_wins_lbl)
        
        main_layout.addWidget(self.red_panel, 5)
        main_layout.addWidget(self.center_panel, 3)
        main_layout.addWidget(self.blue_panel, 5)
        self.setCentralWidget(main_widget)
        
    def update_display(self, is_timeout, timeout_remaining, is_video_review, wins_str_func):
        self.red_name_lbl.setText(self.state.red_name)
        self.blue_name_lbl.setText(self.state.blue_name)
        self.red_score_lbl.setText(str(self.state.red_score))
        self.blue_score_lbl.setText(str(self.state.blue_score))
        self.red_gam_lbl.setText(f"GAM: {self.state.red_gam_jeom}")
        self.blue_gam_lbl.setText(f"GAM: {self.state.blue_gam_jeom}")
        self.red_wins_lbl.setText(wins_str_func(self.state.red_round_wins))
        self.blue_wins_lbl.setText(wins_str_func(self.state.blue_round_wins))
        self.round_lbl.setText(f"ROUND {self.state.current_round} / {self.state.total_rounds}")
        self.bout_court_lbl.setText(f"BOUT: {self.state.bout:02d}  |  COURT: {self.state.court}")
        
        self.video_review_lbl.setVisible(is_video_review)
        if is_video_review:
            self.video_review_lbl.setText("VIDEO REVIEW")
            
        if is_timeout:
            m = timeout_remaining // 60
            s = timeout_remaining % 60
            self.timer_lbl.setText(f"{m}:{s:02d}")
            self.timer_lbl.setStyleSheet("color: #e65100; background: transparent;")
        else:
            m = self.state.timer_seconds // 60
            s = self.state.timer_seconds % 60
            self.timer_lbl.setText(f"{m}:{s:02d}")
            self.timer_lbl.setStyleSheet("color: #111111; background: transparent;")
            
    def win_blink_step(self, winner_side, is_on):
        if winner_side == 'red':
            if is_on:
                self.red_score_lbl.setFont(QFont("Arial", 130, QFont.Weight.Bold))
                self.red_score_lbl.setStyleSheet("color: #ffd700; background-color: #550000; border-radius: 14px;")
                self.red_score_lbl.setText("WIN")
            else:
                self.red_score_lbl.setText("")
        elif winner_side == 'blue':
            if is_on:
                self.blue_score_lbl.setFont(QFont("Arial", 130, QFont.Weight.Bold))
                self.blue_score_lbl.setStyleSheet("color: #ffd700; background-color: #000055; border-radius: 14px;")
                self.blue_score_lbl.setText("WIN")
            else:
                self.blue_score_lbl.setText("")
        elif winner_side == 'both':
            if is_on:
                self.red_score_lbl.setFont(QFont("Arial", 130, QFont.Weight.Bold))
                self.red_score_lbl.setStyleSheet("color: #ffd700; background-color: #550000; border-radius: 14px;")
                self.red_score_lbl.setText("WIN")
                self.blue_score_lbl.setFont(QFont("Arial", 130, QFont.Weight.Bold))
                self.blue_score_lbl.setStyleSheet("color: #ffd700; background-color: #000055; border-radius: 14px;")
                self.blue_score_lbl.setText("WIN")
            else:
                self.red_score_lbl.setText("")
                self.blue_score_lbl.setText("")

    def reset_score_styles(self):
        self.red_score_lbl.setFont(QFont("Arial", 180, QFont.Weight.Bold))
        self.red_score_lbl.setStyleSheet("color: #ffffff; background: transparent;")
        self.blue_score_lbl.setFont(QFont("Arial", 180, QFont.Weight.Bold))
        self.blue_score_lbl.setStyleSheet("color: #ffffff; background: transparent;")

    def keyPressEvent(self, event):
        # Forward key events to main window so operator can control even if spectator window has focus
        if self.parent_main:
            self.parent_main.keyPressEvent(event)
        else:
            super().keyPressEvent(event)


class MainWindow(QMainWindow):
    def __init__(self, port, target_screen_idx=0, auto_cast=True):
        super().__init__()
        self.state = GameState()
        self.port = port
        self.target_screen_idx = target_screen_idx
        self.auto_cast = auto_cast
        self.spectator_window = None
        self.is_preview_mode = False
        self.manually_stopped = False
        self.last_screen_count = len(QGuiApplication.screens())
        self.last_hdmi_connected = check_hdmi_sysfs()
        self.server_thread = None
        
        self.signals = NetworkSignals()
        self.signals.score_update.connect(self.on_score_update)
        self.signals.client_connected.connect(self.on_client_connected)
        self.signals.client_disconnected.connect(self.on_client_disconnected)
        
        self.timer = QTimer()
        self.timer.timeout.connect(self.update_timer)
        self.is_timeout = False
        self.timeout_remaining = 60
        
        self.win_blink_timer = QTimer(self)
        self.win_blink_timer.timeout.connect(self.win_blink_step)
        self.is_blinking_win = False
        self.blink_count = 0
        self.winner_side = None
        
        # Screen change signals from Qt
        QGuiApplication.instance().screenAdded.connect(self.on_screen_added)
        QGuiApplication.instance().screenRemoved.connect(self.on_screen_removed)
        
        # Periodic auto-detection timer (every 1.5 seconds)
        self.hdmi_poll_timer = QTimer(self)
        self.hdmi_poll_timer.timeout.connect(self.check_hdmi_auto)
        self.hdmi_poll_timer.start(1500)
        
        self.init_ui()
        if self.target_screen_idx > 0:
            self.move_to_screen(self.target_screen_idx)
            
        if self.auto_cast:
            QTimer.singleShot(400, self.check_hdmi_auto)
            
        self.start_server(self.port)
        self.update_ui()
        
    def init_ui(self):
        self.setWindowTitle("Taekwondo Scoreboard")
        self.setStyleSheet(APP_STYLE)
        self.showFullScreen()
        
        main_widget = QWidget()
        main_layout = QVBoxLayout(main_widget)
        main_layout.setContentsMargins(8, 8, 8, 8)
        main_layout.setSpacing(8)
        
        top_layout = QHBoxLayout()
        top_layout.setSpacing(8)
        
        # SIDE CONTROL BUTTONS CREATOR (Vertical Capsule / Pill Shape, No Numbers)
        def create_dock_btn(title, key_hint, btn_type, callback):
            text = f"{title}\n[{key_hint}]" if key_hint else title
            b = QPushButton(text)
            b.setFont(QFont("Arial", 10, QFont.Weight.Bold))
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setFixedSize(70, 84)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            
            if btn_type == 'red':
                b.setStyleSheet("""
                    QPushButton {
                        background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #d32f2f, stop:1 #9b1111);
                        color: #ffffff;
                        border: 1.5px solid rgba(255, 200, 200, 0.7);
                        border-radius: 35px;
                        padding: 2px 2px;
                        text-align: center;
                    }
                    QPushButton:hover {
                        background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ef5350, stop:1 #b71c1c);
                        border: 1.5px solid #ffffff;
                    }
                    QPushButton:pressed {
                        background: #6e0000;
                    }
                """)
            elif btn_type == 'blue':
                b.setStyleSheet("""
                    QPushButton {
                        background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #1976d2, stop:1 #0d47a1);
                        color: #ffffff;
                        border: 1.5px solid rgba(200, 230, 255, 0.7);
                        border-radius: 35px;
                        padding: 2px 2px;
                        text-align: center;
                    }
                    QPushButton:hover {
                        background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #42a5f5, stop:1 #1565c0);
                        border: 1.5px solid #ffffff;
                    }
                    QPushButton:pressed {
                        background: #062657;
                    }
                """)
            elif btn_type == 'gam':
                b.setStyleSheet("""
                    QPushButton {
                        background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ff9800, stop:1 #d86900);
                        color: #ffffff;
                        border: 1.5px solid rgba(255, 235, 180, 0.85);
                        border-radius: 35px;
                        padding: 2px 2px;
                        text-align: center;
                    }
                    QPushButton:hover {
                        background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ffb74d, stop:1 #f57c00);
                        border: 1.5px solid #ffffff;
                    }
                    QPushButton:pressed {
                        background: #873600;
                    }
                """)
            elif btn_type == 'deduct_red':
                b.setStyleSheet("""
                    QPushButton {
                        background: rgba(30, 0, 0, 0.65);
                        color: #ffcccc;
                        border: 1.5px solid rgba(255, 130, 130, 0.5);
                        border-radius: 35px;
                        padding: 2px 2px;
                        text-align: center;
                    }
                    QPushButton:hover {
                        background: rgba(50, 0, 0, 0.85);
                        border: 1.5px solid #ffffff;
                        color: #ffffff;
                    }
                    QPushButton:pressed {
                        background: #110000;
                    }
                """)
            elif btn_type == 'deduct_blue':
                b.setStyleSheet("""
                    QPushButton {
                        background: rgba(0, 15, 35, 0.65);
                        color: #cce5ff;
                        border: 1.5px solid rgba(130, 180, 255, 0.5);
                        border-radius: 35px;
                        padding: 2px 2px;
                        text-align: center;
                    }
                    QPushButton:hover {
                        background: rgba(0, 25, 60, 0.85);
                        border: 1.5px solid #ffffff;
                        color: #ffffff;
                    }
                    QPushButton:pressed {
                        background: #000814;
                    }
                """)
            b.clicked.connect(callback)
            return b

        # RED PANEL (Vibrant lighter red sector extending all the way to the side)
        self.red_panel = ColoredPanel(
            "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #c62828, stop:1 #8e0000)",
            border_color="rgba(255, 160, 160, 0.5)",
            border_radius=20,
            orientation='horizontal'
        )
        
        # Red Dock Tray (Vertical pill buttons, no numbers on buttons, no title)
        red_dock = DockTray(theme_color='red')
        red_dock.layout.addWidget(create_dock_btn("Punch", "A", "red", lambda: self.mod_score('red', 1)))
        red_dock.layout.addWidget(create_dock_btn("Chest", "S", "red", lambda: self.mod_score('red', 2)))
        red_dock.layout.addWidget(create_dock_btn("Head", "D", "red", lambda: self.mod_score('red', 3)))
        red_dock.layout.addWidget(create_dock_btn("Gam-Jeom", "R", "gam", lambda: self.mod_gam('red', 1)))
        red_dock.layout.addWidget(create_dock_btn("Deduct", "", "deduct_red", lambda: self.mod_score('red', -1)))
        
        red_dock_col = QWidget()
        red_dock_col.setStyleSheet("background: transparent;")
        red_dock_layout = QVBoxLayout(red_dock_col)
        red_dock_layout.setContentsMargins(0, 0, 0, 0)
        red_dock_layout.setSpacing(0)
        red_dock_layout.addStretch(1)
        red_dock_layout.addWidget(red_dock)
        red_dock_layout.addStretch(1)
        
        # Red Score Display
        self.red_name_lbl = QLabel(self.state.red_name)
        self.red_name_lbl.setFont(QFont("Arial", 40, QFont.Weight.Bold))
        self.red_name_lbl.setStyleSheet("color: #ffffff; background: transparent;")
        self.red_name_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        
        self.red_score_lbl = QLabel("0")
        self.red_score_lbl.setFont(QFont("Arial", 160, QFont.Weight.Bold))
        self.red_score_lbl.setStyleSheet("color: #ffffff; background: transparent;")
        self.red_score_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        
        self.red_gam_lbl = QLabel("GAM: 0")
        self.red_gam_lbl.setFont(QFont("Arial", 30, QFont.Weight.Bold))
        self.red_gam_lbl.setStyleSheet("color: #ffcc00; background: transparent;")
        self.red_gam_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        
        self.red_wins_lbl = QLabel("○ ○ ○")
        self.red_wins_lbl.setFont(QFont("Arial", 40))
        self.red_wins_lbl.setStyleSheet("color: #ffffff; background: transparent;")
        self.red_wins_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        
        red_score_col = QWidget()
        red_score_col.setStyleSheet("background: transparent;")
        red_score_layout = QVBoxLayout(red_score_col)
        red_score_layout.setContentsMargins(0, 0, 0, 0)
        red_score_layout.addWidget(self.red_name_lbl)
        red_score_layout.addStretch(1)
        red_score_layout.addWidget(self.red_score_lbl)
        red_score_layout.addStretch(1)
        red_score_layout.addWidget(self.red_gam_lbl)
        red_score_layout.addWidget(self.red_wins_lbl)
        
        self.red_panel.layout.addWidget(red_dock_col, 0)
        self.red_panel.layout.addWidget(red_score_col, 1)
        
        # CENTER PANEL (White background behind timer)
        self.center_panel = ColoredPanel(
            "#ffffff",
            border_color="rgba(0, 0, 0, 0.15)",
            border_radius=20,
            orientation='vertical'
        )
        self.round_lbl = QLabel("ROUND 1 / 3")
        self.round_lbl.setFont(QFont("Arial", 28, QFont.Weight.Bold))
        self.round_lbl.setStyleSheet("color: #111111; background: transparent;")
        self.round_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        
        self.bout_court_lbl = QLabel("BOUT: 01  |  COURT: A")
        self.bout_court_lbl.setFont(QFont("Arial", 18, QFont.Weight.Bold))
        self.bout_court_lbl.setStyleSheet("color: #444444; background: transparent;")
        self.bout_court_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        
        self.timer_lbl = QLabel("2:00")
        self.timer_lbl.setFont(QFont("Monospace", 90, QFont.Weight.Bold))
        self.timer_lbl.setStyleSheet("color: #111111; background: transparent;")
        self.timer_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        
        self.video_review_lbl = QLabel("")
        self.video_review_lbl.setFont(QFont("Arial", 25, QFont.Weight.Bold))
        self.video_review_lbl.setStyleSheet("color: #d84315; font-weight: bold; background: #fff3e0; border-radius: 8px; padding: 4px;")
        self.video_review_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.video_review_lbl.setVisible(False)
        
        btn_start = QPushButton("▶ START")
        btn_start.setFont(QFont("Arial", 16, QFont.Weight.Bold))
        btn_start.setFixedHeight(48)
        btn_start.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_start.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_start.setStyleSheet("""
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #2e7d32, stop:1 #1b5e20);
                color: #ffffff;
                border: 1.5px solid #4caf50;
                border-radius: 24px;
                padding: 4px 16px;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #388e3c, stop:1 #25792c);
                border: 1.5px solid #81c784;
            }
            QPushButton:pressed {
                background: #134517;
            }
        """)
        btn_start.clicked.connect(self.start_timer)
        
        btn_pause = QPushButton("⏸ PAUSE")
        btn_pause.setFont(QFont("Arial", 16, QFont.Weight.Bold))
        btn_pause.setFixedHeight(48)
        btn_pause.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_pause.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_pause.setStyleSheet("""
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #f57f17, stop:1 #bc5100);
                color: #ffffff;
                border: 1.5px solid #ffb74d;
                border-radius: 24px;
                padding: 4px 16px;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ffa726, stop:1 #d86900);
                border: 1.5px solid #ffe0b2;
            }
            QPushButton:pressed {
                background: #7a3500;
            }
        """)
        btn_pause.clicked.connect(self.pause_timer)
        
        btn_reset = QPushButton("↺ RESET TIMER")
        btn_reset.setFont(QFont("Arial", 16, QFont.Weight.Bold))
        btn_reset.setFixedHeight(48)
        btn_reset.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_reset.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_reset.setStyleSheet("""
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #37474f, stop:1 #21272b);
                color: #ffffff;
                border: 1.5px solid #607d8b;
                border-radius: 24px;
                padding: 4px 16px;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #455a64, stop:1 #2d373c);
                border: 1.5px solid #90a4ae;
            }
            QPushButton:pressed {
                background: #141a1d;
            }
        """)
        btn_reset.clicked.connect(self.reset_timer)
        
        self.center_panel.layout.addWidget(self.round_lbl)
        self.center_panel.layout.addWidget(self.bout_court_lbl)
        self.center_panel.layout.addStretch()
        self.center_panel.layout.addWidget(self.video_review_lbl)
        self.center_panel.layout.addWidget(self.timer_lbl)
        self.center_panel.layout.addStretch()
        self.center_panel.layout.addWidget(btn_start)
        self.center_panel.layout.addWidget(btn_pause)
        self.center_panel.layout.addWidget(btn_reset)
        
        # BLUE PANEL (Vibrant lighter blue sector extending all the way to the side)
        self.blue_panel = ColoredPanel(
            "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #1565c0, stop:1 #0c438b)",
            border_color="rgba(160, 205, 255, 0.5)",
            border_radius=20,
            orientation='horizontal'
        )
        
        # Blue Score Display
        self.blue_name_lbl = QLabel(self.state.blue_name)
        self.blue_name_lbl.setFont(QFont("Arial", 40, QFont.Weight.Bold))
        self.blue_name_lbl.setStyleSheet("color: #ffffff; background: transparent;")
        self.blue_name_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        
        self.blue_score_lbl = QLabel("0")
        self.blue_score_lbl.setFont(QFont("Arial", 160, QFont.Weight.Bold))
        self.blue_score_lbl.setStyleSheet("color: #ffffff; background: transparent;")
        self.blue_score_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        
        self.blue_gam_lbl = QLabel("GAM: 0")
        self.blue_gam_lbl.setFont(QFont("Arial", 30, QFont.Weight.Bold))
        self.blue_gam_lbl.setStyleSheet("color: #ffcc00; background: transparent;")
        self.blue_gam_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        
        self.blue_wins_lbl = QLabel("○ ○ ○")
        self.blue_wins_lbl.setFont(QFont("Arial", 40))
        self.blue_wins_lbl.setStyleSheet("color: #ffffff; background: transparent;")
        self.blue_wins_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        
        blue_score_col = QWidget()
        blue_score_col.setStyleSheet("background: transparent;")
        blue_score_layout = QVBoxLayout(blue_score_col)
        blue_score_layout.setContentsMargins(0, 0, 0, 0)
        blue_score_layout.addWidget(self.blue_name_lbl)
        blue_score_layout.addStretch(1)
        blue_score_layout.addWidget(self.blue_score_lbl)
        blue_score_layout.addStretch(1)
        blue_score_layout.addWidget(self.blue_gam_lbl)
        blue_score_layout.addWidget(self.blue_wins_lbl)
        
        # Blue Dock Tray (Vertical pill buttons, no numbers on buttons, no title)
        blue_dock = DockTray(theme_color='blue')
        blue_dock.layout.addWidget(create_dock_btn("Punch", "J", "blue", lambda: self.mod_score('blue', 1)))
        blue_dock.layout.addWidget(create_dock_btn("Chest", "K", "blue", lambda: self.mod_score('blue', 2)))
        blue_dock.layout.addWidget(create_dock_btn("Head", "L", "blue", lambda: self.mod_score('blue', 3)))
        blue_dock.layout.addWidget(create_dock_btn("Gam-Jeom", "U", "gam", lambda: self.mod_gam('blue', 1)))
        blue_dock.layout.addWidget(create_dock_btn("Deduct", "", "deduct_blue", lambda: self.mod_score('blue', -1)))
        
        blue_dock_col = QWidget()
        blue_dock_col.setStyleSheet("background: transparent;")
        blue_dock_layout = QVBoxLayout(blue_dock_col)
        blue_dock_layout.setContentsMargins(0, 0, 0, 0)
        blue_dock_layout.setSpacing(0)
        blue_dock_layout.addStretch(1)
        blue_dock_layout.addWidget(blue_dock)
        blue_dock_layout.addStretch(1)
        
        self.blue_panel.layout.addWidget(blue_score_col, 1)
        self.blue_panel.layout.addWidget(blue_dock_col, 0)

        # ASSEMBLE 3-SECTOR TOP LAYOUT (No side gaps, sectors extend to margins)
        top_layout.addWidget(self.red_panel, 5)
        top_layout.addWidget(self.center_panel, 3)
        top_layout.addWidget(self.blue_panel, 5)
        
        main_layout.addLayout(top_layout, 1)
        
        # BOTTOM BAR (Match controls only - floating dock tray style)
        bottom_container = QWidget()
        bottom_cont_layout = QHBoxLayout(bottom_container)
        bottom_cont_layout.setContentsMargins(10, 0, 10, 8)
        
        bottom_widget = QFrame()
        bottom_widget.setStyleSheet("""
            QFrame {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(28, 28, 32, 0.95), stop:1 rgba(18, 18, 22, 0.98));
                border: 1.5px solid rgba(255, 255, 255, 0.12);
                border-radius: 22px;
            }
        """)
        bottom_bar_layout = QHBoxLayout(bottom_widget)
        bottom_bar_layout.setContentsMargins(16, 8, 16, 8)
        bottom_bar_layout.setSpacing(10)
        
        btn_timeout = QPushButton("⏱ TIMEOUT")
        btn_timeout.clicked.connect(self.timeout_action)
        btn_video = QPushButton("📹 VIDEO REVIEW")
        btn_video.clicked.connect(self.video_review_action)
        btn_rsc = QPushButton("🛑 RSC")
        btn_rsc.clicked.connect(self.rsc_action)
        btn_next_round = QPushButton("⏭ NEXT ROUND")
        btn_next_round.clicked.connect(self.next_round_action)
        btn_reset_match = QPushButton("🔄 RESET")
        btn_reset_match.clicked.connect(self.reset_match_action)
        self.btn_hdmi = QPushButton("🖥 CAST HDMI [F10]")
        self.btn_hdmi.clicked.connect(self.toggle_hdmi_spectator)
        btn_settings = QPushButton("⚙ SETTINGS")
        btn_settings.clicked.connect(self.open_settings)
        btn_quit = QPushButton("✕ QUIT")
        btn_quit.clicked.connect(self.quit_app_action)
        
        for b in [btn_timeout, btn_video, btn_rsc, btn_next_round, btn_reset_match, btn_settings]:
            b.setFont(QFont("Arial", 11, QFont.Weight.Bold))
            b.setFixedHeight(38)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet("""
                QPushButton {
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #33383d, stop:1 #22262a);
                    color: #ffffff;
                    border: 1px solid rgba(255, 255, 255, 0.2);
                    border-radius: 19px;
                    padding: 4px 14px;
                }
                QPushButton:hover {
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #444b52, stop:1 #2d3338);
                    border: 1px solid rgba(255, 255, 255, 0.4);
                }
                QPushButton:pressed {
                    background: #181b1d;
                }
            """)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            bottom_bar_layout.addWidget(b)

        self.btn_hdmi.setFont(QFont("Arial", 11, QFont.Weight.Bold))
        self.btn_hdmi.setFixedHeight(38)
        self.btn_hdmi.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_hdmi.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.update_hdmi_btn_text()
        bottom_bar_layout.addWidget(self.btn_hdmi)
            
        btn_quit.setFont(QFont("Arial", 11, QFont.Weight.Bold))
        btn_quit.setFixedHeight(38)
        btn_quit.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_quit.setStyleSheet("""
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #a81c1c, stop:1 #700c0c);
                color: white;
                border: 1.5px solid rgba(255, 120, 120, 0.6);
                border-radius: 19px;
                padding: 4px 16px;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #c42727, stop:1 #8e1212);
                border: 1.5px solid #ffa0a0;
            }
            QPushButton:pressed {
                background: #500808;
            }
        """)
        btn_quit.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        bottom_bar_layout.addWidget(btn_quit)
        
        self.server_status_lbl = QLabel("● Running (0 clients)")
        self.server_status_lbl.setStyleSheet("color: #00ff66; font-weight: bold; font-size: 11pt; padding-left: 8px;")
        bottom_bar_layout.addWidget(self.server_status_lbl)
        
        bottom_cont_layout.addWidget(bottom_widget)
        main_layout.addWidget(bottom_container)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFocus()
        
        self.setCentralWidget(main_widget)
        
    def on_screen_added(self, screen):
        self.manually_stopped = False
        self.check_hdmi_auto()

    def on_screen_removed(self, screen):
        self.manually_stopped = False
        self.check_hdmi_auto()

    def check_hdmi_auto(self):
        screens = QGuiApplication.screens()
        screen_count = len(screens)
        hdmi_connected = check_hdmi_sysfs()
        
        hardware_changed = (screen_count != self.last_screen_count) or (hdmi_connected != self.last_hdmi_connected)
        if hardware_changed:
            self.last_screen_count = screen_count
            self.last_hdmi_connected = hdmi_connected
            self.manually_stopped = False
            
        if not self.auto_cast:
            self.update_hdmi_btn_text()
            return

        has_external = (screen_count > 1)
        
        if has_external:
            if not self.manually_stopped:
                # If spectator is not open, or if it was in single-screen preview mode, open full-screen on external display
                if self.spectator_window is None or not self.spectator_window.isVisible() or self.is_preview_mode:
                    if self.spectator_window and self.is_preview_mode:
                        self.stop_spectator()
                    ext_screen = self.get_external_screen()
                    if ext_screen:
                        self.start_spectator(ext_screen)
        else:
            # Single monitor connected (HDMI unplugged)
            # If spectator window was open full-screen on external display, close it automatically
            if self.spectator_window and self.spectator_window.isVisible() and not self.is_preview_mode:
                self.stop_spectator()
                
        self.update_hdmi_btn_text()

    def get_external_screen(self):
        screens = QGuiApplication.screens()
        if len(screens) <= 1:
            return None
            
        # 1. Prefer screen with 'HDMI' in its name
        for s in screens:
            if "HDMI" in s.name().upper():
                return s
                
        # 2. Prefer any external port (DP, VGA, TV) except internal eDP
        for s in screens:
            name_u = s.name().upper()
            if any(ext in name_u for ext in ["DP-", "DISPLAYPORT", "VGA", "TV"]):
                if not name_u.startswith("EDP"):
                    return s

        # 3. Any screen that is not the main operator window's screen
        curr_screen = self.screen()
        for s in screens:
            if s != curr_screen:
                return s
                
        return screens[1]

    def start_spectator(self, target_screen=None):
        if self.spectator_window and self.spectator_window.isVisible():
            return
            
        self.spectator_window = SpectatorWindow(self.state, parent_main=self)
        screens = QGuiApplication.screens()
        
        if target_screen is None:
            target_screen = self.get_external_screen()
            
        if target_screen is not None:
            self.is_preview_mode = False
            geom = target_screen.geometry()
            self.spectator_window.setGeometry(geom)
            self.spectator_window.showNormal()
            if self.spectator_window.windowHandle():
                self.spectator_window.windowHandle().setScreen(target_screen)
            self.spectator_window.showFullScreen()
        else:
            self.is_preview_mode = True
            self.spectator_window.resize(1024, 576)
            self.spectator_window.showNormal()
            
        self.update_spectator()
        self.update_hdmi_btn_text()

    def stop_spectator(self):
        if self.spectator_window:
            self.spectator_window.close()
            self.spectator_window = None
        self.is_preview_mode = False
        self.update_hdmi_btn_text()

    def toggle_hdmi_spectator(self):
        play_sound("sound_click.wav")
        if self.spectator_window and self.spectator_window.isVisible():
            self.manually_stopped = True
            self.stop_spectator()
        else:
            self.manually_stopped = False
            self.start_spectator()

    def update_hdmi_btn_text(self):
        if not hasattr(self, 'btn_hdmi') or self.btn_hdmi is None:
            return
        screens = QGuiApplication.screens()
        is_casting = self.spectator_window is not None and self.spectator_window.isVisible()
        
        if is_casting:
            if not self.is_preview_mode:
                self.btn_hdmi.setText("🖥 AUTO-CASTING HDMI [F10]")
            else:
                self.btn_hdmi.setText("🖥 PREVIEW OPEN [F10]")
            self.btn_hdmi.setStyleSheet("""
                QPushButton {
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #00897b, stop:1 #004d40);
                    color: #ffffff;
                    border: 1.5px solid #80cbc4;
                    border-radius: 19px;
                    padding: 4px 14px;
                    font-weight: bold;
                }
                QPushButton:hover {
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #26a69a, stop:1 #00695c);
                    border: 1.5px solid #ffffff;
                }
                QPushButton:pressed {
                    background: #00332c;
                }
            """)
        else:
            if len(screens) > 1:
                self.btn_hdmi.setText("🖥 HDMI READY [F10]")
                self.btn_hdmi.setStyleSheet("""
                    QPushButton {
                        background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #0277bd, stop:1 #01579b);
                        color: #ffffff;
                        border: 1px solid rgba(129, 212, 250, 0.5);
                        border-radius: 19px;
                        padding: 4px 14px;
                        font-weight: bold;
                    }
                    QPushButton:hover {
                        background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #039be5, stop:1 #0288d1);
                        border: 1px solid #ffffff;
                    }
                    QPushButton:pressed {
                        background: #013b68;
                    }
                """)
            else:
                self.btn_hdmi.setText("🖥 NO HDMI (PREVIEW) [F10]")
                self.btn_hdmi.setStyleSheet("""
                    QPushButton {
                        background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #424242, stop:1 #262626);
                        color: #bbbbbb;
                        border: 1px solid rgba(255, 255, 255, 0.2);
                        border-radius: 19px;
                        padding: 4px 14px;
                        font-weight: bold;
                    }
                    QPushButton:hover {
                        background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #555555, stop:1 #333333);
                        border: 1px solid #ffffff;
                        color: #ffffff;
                    }
                    QPushButton:pressed {
                        background: #1a1a1a;
                    }
                """)

    def update_spectator(self):
        if self.spectator_window and self.spectator_window.isVisible():
            is_vr = self.video_review_lbl.isVisible()
            self.spectator_window.update_display(
                self.is_timeout,
                self.timeout_remaining,
                is_vr,
                self.get_wins_str
            )

    def move_to_screen(self, screen_idx):
        screens = QGuiApplication.screens()
        if 0 <= screen_idx < len(screens):
            target = screens[screen_idx]
            was_fs = self.isFullScreen()
            self.showNormal()
            geom = target.geometry()
            self.move(geom.left() + 40, geom.top() + 40)
            if self.windowHandle():
                self.windowHandle().setScreen(target)
            if was_fs:
                self.showFullScreen()
            self.target_screen_idx = screen_idx

    def cycle_screen(self):
        screens = QGuiApplication.screens()
        if len(screens) > 1:
            next_idx = (self.target_screen_idx + 1) % len(screens)
            self.move_to_screen(next_idx)

    def start_server(self, port):
        if self.server_thread:
            self.server_thread.stop()
        self.server_thread = ServerThread(port, self.signals, self.state)
        self.server_thread.start()
        
    def on_score_update(self, state_dict):
        self.state.red_score = state_dict['red_score']
        self.state.blue_score = state_dict['blue_score']
        self.state.red_gam_jeom = state_dict['red_gam_jeom']
        self.state.blue_gam_jeom = state_dict['blue_gam_jeom']
        self.update_ui()
        
    def on_client_connected(self, addr):
        c = len(self.server_thread.clients)
        self.server_status_lbl.setText(f"● Running ({c} clients)")
        self.server_status_lbl.setStyleSheet("color: #00ff00; font-weight: bold;")

    def on_client_disconnected(self, addr):
        c = len(self.server_thread.clients)
        self.server_status_lbl.setText(f"● Running ({c} clients)")

    def mod_score(self, color, amt):
        if self.is_blinking_win:
            return
        if amt > 0:
            play_sound("sound_kick.mp3")
        else:
            play_sound("sound_click.wav")
        if color == 'red':
            self.state.red_score = max(0, self.state.red_score + amt)
        else:
            self.state.blue_score = max(0, self.state.blue_score + amt)
        self.broadcast_state(event="score", extra={"side": color, "delta": amt})
        self.update_ui()
        
    def mod_gam(self, color, amt):
        if self.is_blinking_win:
            return
        play_sound("sound_kick.mp3")
        if color == 'red':
            self.state.red_gam_jeom += amt
            self.state.blue_score += amt
        else:
            self.state.blue_gam_jeom += amt
            self.state.red_score += amt
        self.broadcast_state(event="score", extra={"gam_jeom": color, "delta": amt})
        self.update_ui()
        
    def broadcast_state(self, event=None, extra=None):
        if self.server_thread:
            self.server_thread.broadcast_state(event=event, extra=extra)
            
    def get_wins_str(self, wins):
        s = ""
        for i in range(self.state.total_rounds):
            if i < wins:
                s += "● "
            else:
                s += "○ "
        return s.strip()
        
    def update_ui(self):
        self.red_name_lbl.setText(self.state.red_name)
        self.blue_name_lbl.setText(self.state.blue_name)
        if not self.is_blinking_win:
            self.red_score_lbl.setText(str(self.state.red_score))
            self.blue_score_lbl.setText(str(self.state.blue_score))
        self.red_gam_lbl.setText(f"GAM: {self.state.red_gam_jeom}")
        self.blue_gam_lbl.setText(f"GAM: {self.state.blue_gam_jeom}")
        
        self.red_wins_lbl.setText(self.get_wins_str(self.state.red_round_wins))
        self.blue_wins_lbl.setText(self.get_wins_str(self.state.blue_round_wins))
        
        self.round_lbl.setText(f"ROUND {self.state.current_round} / {self.state.total_rounds}")
        self.bout_court_lbl.setText(f"BOUT: {self.state.bout:02d}  |  COURT: {self.state.court}")
        
        if self.is_timeout:
            m = self.timeout_remaining // 60
            s = self.timeout_remaining % 60
            self.timer_lbl.setText(f"{m}:{s:02d}")
            self.timer_lbl.setStyleSheet("color: #e65100; background: transparent;")
        else:
            m = self.state.timer_seconds // 60
            s = self.state.timer_seconds % 60
            self.timer_lbl.setText(f"{m}:{s:02d}")
            self.timer_lbl.setStyleSheet("color: #111111; background: transparent;")
            
        self.update_spectator()

    def start_timer(self):
        if self.is_blinking_win:
            return
        play_sound("sound_click.wav")
        if not self.timer.isActive():
            self.timer.start(1000)
            if not self.is_timeout and self.state.timer_seconds == self.state.round_duration:
                play_sound("bronze_bell.ogg")
            self.video_review_lbl.setVisible(False)
            self.broadcast_state(event="play", extra={"timer_seconds": self.state.timer_seconds})
            self.update_spectator()
            
    def pause_timer(self):
        play_sound("sound_click.wav")
        self.timer.stop()
        self.broadcast_state(event="pause", extra={"timer_seconds": self.state.timer_seconds})
        
    def reset_timer(self):
        play_sound("sound_click.wav")
        self.timer.stop()
        self.is_timeout = False
        self.state.timer_seconds = self.state.round_duration
        self.broadcast_state(event="timer", extra={"timer_seconds": self.state.round_duration})
        self.update_ui()
        
    def update_timer(self):
        if self.is_timeout:
            if self.timeout_remaining > 0:
                self.timeout_remaining -= 1
            else:
                self.is_timeout = False
                self.timer.stop()
        else:
            if self.state.timer_seconds > 0:
                self.state.timer_seconds -= 1
                self.broadcast_state(event="timer", extra={"timer_seconds": self.state.timer_seconds})
            if self.state.timer_seconds == 0:
                self.timer.stop()
                play_sound("sound_horn.ogg")
                self.handle_round_end()
        self.update_ui()
        
    def handle_round_end(self):
        if self.state.red_score > self.state.blue_score:
            self.state.red_round_wins += 1
        elif self.state.blue_score > self.state.red_score:
            self.state.blue_round_wins += 1
            
        self.update_ui()
        
        # In Round 3 (or at end of match), declare winner by points on the score sector
        if self.state.current_round >= self.state.total_rounds:
            if self.state.red_score > self.state.blue_score:
                self.start_win_blink('red')
            elif self.state.blue_score > self.state.red_score:
                self.start_win_blink('blue')
            else:
                # Tie on points: tiebreaker by round wins, then gam-jeom
                if self.state.red_round_wins > self.state.blue_round_wins:
                    self.start_win_blink('red')
                elif self.state.blue_round_wins > self.state.red_round_wins:
                    self.start_win_blink('blue')
                elif self.state.red_gam_jeom < self.state.blue_gam_jeom:
                    self.start_win_blink('red')
                elif self.state.blue_gam_jeom < self.state.red_gam_jeom:
                    self.start_win_blink('blue')
                else:
                    self.start_win_blink('both')

    def start_win_blink(self, winner_side):
        self.is_blinking_win = True
        self.winner_side = winner_side
        self.blink_count = 0
        
        self.timer.stop()
        self.is_timeout = False
        play_sound("bronze_bell.ogg")
        
        win_role = 2 if winner_side == 'red' else (1 if winner_side == 'blue' else 0)
        self.broadcast_state(event="win", extra={"winner": winner_side, "win_role": win_role})
        
        # 350ms interval: 14 steps = 7 ON + 7 OFF = 7 full blinks
        self.win_blink_timer.start(350)
        self.win_blink_step()

    def win_blink_step(self):
        if not self.is_blinking_win:
            return
            
        if self.blink_count >= 14:
            # 7 full blinks completed -> reset back to round 1
            self.win_blink_timer.stop()
            self.is_blinking_win = False
            self.reset_match_to_round_1()
            return

        is_on = (self.blink_count % 2 == 0)
        self.blink_count += 1
        
        if self.spectator_window and self.spectator_window.isVisible():
            self.spectator_window.win_blink_step(self.winner_side, is_on)

        if self.winner_side == 'red':
            if is_on:
                self.red_score_lbl.setFont(QFont("Arial", 110, QFont.Weight.Bold))
                self.red_score_lbl.setStyleSheet("color: #ffd700; background-color: #550000; border-radius: 12px;")
                self.red_score_lbl.setText("WIN")
            else:
                self.red_score_lbl.setText("")
        elif self.winner_side == 'blue':
            if is_on:
                self.blue_score_lbl.setFont(QFont("Arial", 110, QFont.Weight.Bold))
                self.blue_score_lbl.setStyleSheet("color: #ffd700; background-color: #000055; border-radius: 12px;")
                self.blue_score_lbl.setText("WIN")
            else:
                self.blue_score_lbl.setText("")
        elif self.winner_side == 'both':
            if is_on:
                self.red_score_lbl.setFont(QFont("Arial", 110, QFont.Weight.Bold))
                self.red_score_lbl.setStyleSheet("color: #ffd700; background-color: #550000; border-radius: 12px;")
                self.red_score_lbl.setText("WIN")
                self.blue_score_lbl.setFont(QFont("Arial", 110, QFont.Weight.Bold))
                self.blue_score_lbl.setStyleSheet("color: #ffd700; background-color: #000055; border-radius: 12px;")
                self.blue_score_lbl.setText("WIN")
            else:
                self.red_score_lbl.setText("")
                self.blue_score_lbl.setText("")

    def reset_match_to_round_1(self):
        self.timer.stop()
        if self.win_blink_timer.isActive():
            self.win_blink_timer.stop()
        self.is_blinking_win = False
        self.winner_side = None
        
        self.state.current_round = 1
        self.state.timer_seconds = self.state.round_duration
        self.state.red_score = 0
        self.state.blue_score = 0
        self.state.red_gam_jeom = 0
        self.state.blue_gam_jeom = 0
        self.state.red_round_wins = 0
        self.state.blue_round_wins = 0
        self.is_timeout = False
        self.video_review_lbl.setVisible(False)
        
        # Reset score label styles and fonts back to default
        self.red_score_lbl.setFont(QFont("Arial", 160, QFont.Weight.Bold))
        self.red_score_lbl.setStyleSheet("color: #ffffff; background-color: transparent;")
        self.blue_score_lbl.setFont(QFont("Arial", 160, QFont.Weight.Bold))
        self.blue_score_lbl.setStyleSheet("color: #ffffff; background-color: transparent;")
        
        if self.spectator_window and self.spectator_window.isVisible():
            self.spectator_window.reset_score_styles()
            
        self.broadcast_state(event="round", extra={"current_round": 1, "timer_seconds": self.state.round_duration})
        self.update_ui()

    def timeout_action(self):
        play_sound("sound_click.wav")
        self.timer.stop()
        self.is_timeout = True
        self.timeout_remaining = 60
        self.timer.start(1000)
        self.update_ui()
        
    def video_review_action(self):
        play_sound("sound_click.wav")
        self.timer.stop()
        self.video_review_lbl.setText("VIDEO REVIEW")
        self.video_review_lbl.setVisible(True)
        self.update_spectator()
        
    def rsc_action(self):
        if self.is_blinking_win:
            return
        play_sound("sound_click.wav")
        self.timer.stop()
        winner, ok = QInputDialog.getItem(self, "RSC", "Select Winner by RSC:", ["RED", "BLUE"], 0, False)
        if ok and winner:
            if winner == "RED":
                self.state.red_round_wins = self.state.total_rounds
                self.start_win_blink('red')
            else:
                self.state.blue_round_wins = self.state.total_rounds
                self.start_win_blink('blue')
            
    def next_round_action(self):
        if self.is_blinking_win:
            return
        play_sound("sound_click.wav")
        self.timer.stop()
        if self.state.current_round < self.state.total_rounds:
            self.state.current_round += 1
            self.state.timer_seconds = self.state.round_duration
            self.state.red_score = 0
            self.state.blue_score = 0
            self.is_timeout = False
            self.video_review_lbl.setVisible(False)
            self.broadcast_state(event="round", extra={"current_round": self.state.current_round, "timer_seconds": self.state.round_duration})
            self.update_ui()
        else:
            self.handle_round_end()
        
    def reset_match_action(self):
        play_sound("sound_click.wav")
        reply = QMessageBox.question(self, "Reset", "Reset match completely?", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            self.reset_match_to_round_1()
            
    def open_settings(self):
        play_sound("sound_click.wav")
        dlg = SettingsDialog(self.state, self.port, self)
        if dlg.exec():
            vals = dlg.get_values()
            self.state.red_name = vals["red_name"]
            self.state.blue_name = vals["blue_name"]
            self.state.bout = vals["bout"]
            self.state.court = vals["court"]
            self.state.round_duration = vals["round_duration"]
            self.state.total_rounds = vals["total_rounds"]
            
            if self.state.timer_seconds > self.state.round_duration:
                self.state.timer_seconds = self.state.round_duration
                
            if "auto_cast" in vals:
                self.auto_cast = vals["auto_cast"]
                if self.auto_cast:
                    self.check_hdmi_auto()

            new_port = vals["port"]
            if new_port != self.port:
                self.port = new_port
                self.start_server(self.port)
                
            self.broadcast_state(event="settings")
            self.update_ui()

    def quit_app_action(self):
        play_sound("sound_click.wav")
        reply = QMessageBox.question(
            self, "Quit Application",
            "Are you sure you want to close the scoreboard application?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.close()

    def closeEvent(self, event):
        if hasattr(self, 'hdmi_poll_timer') and self.hdmi_poll_timer.isActive():
            self.hdmi_poll_timer.stop()
        if self.server_thread:
            self.server_thread.stop()
        if self.spectator_window:
            self.spectator_window.close()
        event.accept()
        QApplication.instance().quit()

    def keyPressEvent(self, event):
        key = event.key()
        text = event.text().upper()

        # RED CONTROLS (Left Hand)
        if key == Qt.Key.Key_A or text == 'A':
            self.mod_score('red', 1)   # A = Red +1 (Punch)
        elif key == Qt.Key.Key_S or text == 'S':
            self.mod_score('red', 2)   # S = Red +2 (Chest Guard)
        elif key == Qt.Key.Key_D or text == 'D':
            self.mod_score('red', 3)   # D = Red +3 (Head)
        elif key == Qt.Key.Key_R or text == 'R':
            self.mod_gam('red', 1)    # R = Gam-Jeom to Red (gives +1 to Blue)

        # BLUE CONTROLS (Right Hand)
        elif key == Qt.Key.Key_J or text == 'J':
            self.mod_score('blue', 1)  # J = Blue +1 (Punch)
        elif key == Qt.Key.Key_K or text == 'K':
            self.mod_score('blue', 2)  # K = Blue +2 (Chest Guard)
        elif key == Qt.Key.Key_L or text == 'L':
            self.mod_score('blue', 3)  # L = Blue +3 (Head)
        elif key == Qt.Key.Key_U or text == 'U':
            self.mod_gam('blue', 1)   # U = Gam-Jeom to Blue (gives +1 to Red)

        # TIMER & APP CONTROLS
        elif key == Qt.Key.Key_Space:
            if self.timer.isActive():
                self.pause_timer()
            else:
                self.start_timer()
        elif key == Qt.Key.Key_Escape:
            self.quit_app_action()
        elif key == Qt.Key.Key_F9:
            self.cycle_screen()
        elif key == Qt.Key.Key_F10:
            self.toggle_hdmi_spectator()
        elif key == Qt.Key.Key_F11:
            if self.isFullScreen():
                self.showNormal()
            else:
                self.showFullScreen()
        else:
            super().keyPressEvent(event)

def main():
    parser = argparse.ArgumentParser(description="Taekwondo Scoreboard System with Dual-Display HDMI Auto-Cast")
    parser.add_argument("--port", type=int, default=5555, help="TCP Server port for sensor clients")
    parser.add_argument("--screen", type=int, default=0, help="Display index for main control window (default 0)")
    parser.add_argument("--no-auto-cast", action="store_true", help="Disable automatic HDMI detection and auto-cast")
    parser.add_argument("--cast", action="store_true", help="Force immediate cast on startup (auto-cast is on by default)")
    parser.add_argument("--check", action="store_true", help="Perform syntax check only")
    args = parser.parse_args()
    
    if args.check:
        print("Syntax OK")
        sys.exit(0)
        
    app = QApplication(sys.argv)
    window = MainWindow(args.port, target_screen_idx=args.screen, auto_cast=not args.no_auto_cast)
    sys.exit(app.exec())

if __name__ == "__main__":
    main()
