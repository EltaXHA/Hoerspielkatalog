from pathlib import Path

from app import settings


def test_posix_collection_root_is_accepted_for_nas():
    assert settings.normalize_collection_root('/collection') == '/collection'


def test_legacy_windows_path_maps_to_nas_mount(monkeypatch):
    monkeypatch.setattr(settings, 'LEGACY_COLLECTION_ROOT', 'Z:\\')

    resolved = settings.resolve_collection_path(
        r'Z:\A-Team\Folge 01\01.mp3', '/collection')

    assert resolved == Path('/collection/A-Team/Folge 01/01.mp3')
    assert settings.is_within_collection(
        r'Z:\A-Team\Folge 01\01.mp3', '/collection')


def test_unrelated_windows_drive_is_not_mapped_to_nas(monkeypatch):
    monkeypatch.setattr(settings, 'LEGACY_COLLECTION_ROOT', 'Z:\\')
    assert settings.resolve_collection_path(r'C:\private\file.mp3', '/collection') is None
