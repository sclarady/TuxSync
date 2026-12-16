# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""Configuration and filesystem locations."""
import json
import os
from dataclasses import dataclass, field, asdict
from pathlib import Path

MODES = ("two-way", "backup", "download")
MIN_MINUTES, MAX_MINUTES = 1, 60        # range offered in the settings window; the file allows 10 s to 24 h


def minutes_to_seconds(minutes):
    return int(minutes) * 60


def seconds_to_minutes(seconds):
    """Whole minutes for display, clamped to what the window offers (at least 1, at most 60)."""
    return max(MIN_MINUTES, min(MAX_MINUTES, round(int(seconds) / 60)))


@dataclass
class Paths:
    config_dir: Path
    data_dir: Path
    state_dir: Path

    @classmethod
    def default(cls):
        home = Path.home()
        return cls(
            Path(os.environ.get("XDG_CONFIG_HOME", home / ".config")) / "cleardrive",
            Path(os.environ.get("XDG_DATA_HOME", home / ".local/share")) / "cleardrive",
            Path(os.environ.get("XDG_STATE_HOME", home / ".local/state")) / "cleardrive",
        )

    def ensure(self):
        for d in (self.config_dir, self.data_dir, self.state_dir):
            d.mkdir(parents=True, exist_ok=True)

    @property
    def config_file(self): return self.config_dir / "config.json"
    @property
    def client_secret(self): return self.config_dir / "client_secret.json"
    @property
    def token(self): return self.config_dir / "token.json"
    @property
    def db(self): return self.state_dir / "state.db"
    @property
    def log_file(self): return self.state_dir / "cleardrive.log"
    @property
    def status_file(self): return self.state_dir / "status.json"
    @property
    def trash(self): return self.data_dir / "trash"
    @property
    def account_file(self): return self.state_dir / "account.json"
    @property
    def accounts_dir(self): return self.state_dir / "accounts"
    @property
    def pending_token(self): return self.config_dir / "token.pending.json"


@dataclass
class Config:
    root: str = str(Path.home() / "Google Drive")
    remote_root: str = "root"          # "root" = My Drive, or a folder ID
    mode: str = "download"              # two-way | backup | download
    interval: int = 60                 # seconds between remote checks
    ignore: list = field(default_factory=list)   # extra glob patterns (names)
    guard_min: int = 20                # deletions always allowed up to this many
    guard_fraction: float = 0.25       # ...or this fraction of tracked items
    propagate_deletes: bool = False
    trash_days: int = 0               # local recovery trash retention

    backup_interval: int = 900         # seconds between runs of the additional backup locations

    locations: list = field(default_factory=list)
    unlimited_deletes: bool = False
    tray_appearance: str = "auto"  # auto | light | dark (icon foreground)
    folder_icon: bool = True       # show the TuxSync icon on the sync folder in the file manager
    check_updates: bool = True     # once a day, read tuxsync.com/latest.json and say when a newer version is out

    def validate(self):
        if self.tray_appearance not in ("auto", "light", "dark"):
            raise ValueError("invalid tray icon appearance")
        if self.mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        if not (10 <= int(self.interval) <= 86400):
            raise ValueError("interval must be between 10 and 86400 seconds")
        if not (30 <= int(self.backup_interval) <= 7 * 86400):
            raise ValueError("backup_interval must be between 30 seconds and 7 days")
        if not self.root:
            raise ValueError("root is required")

    @classmethod
    def load(cls, paths: Paths):
        cfg = cls()
        if paths.config_file.exists():
            data = json.loads(paths.config_file.read_text())
            for k, v in data.items():
                if hasattr(cfg, k):
                    setattr(cfg, k, v)
        cfg.validate()
        return cfg

    def save(self, paths: Paths):
        self.validate()
        paths.ensure()
        tmp = paths.config_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2))
        os.replace(tmp, paths.config_file)
