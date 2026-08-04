from app.parser import decode_directory_list, find_covers, parse_audio_path


def test_cp850_decode():
    text, encoding = decode_directory_list("Z:\\Fünf Freunde\\001 - Test.mp3".encode("cp850"))
    assert encoding == "cp850"
    assert "Fünf Freunde" in text


def test_single_file_is_episode():
    item = parse_audio_path(r"Z:\A-Team (EUROPA 1990)\A-Team 001 - Verschollen in Mexico.mp3")
    assert item is not None
    assert item.series_name == "A-Team"
    assert item.episode_number == "001"
    assert item.episode_title == "Verschollen in Mexico"
    assert item.publisher == "EUROPA"
    assert item.episode_key.startswith("file:")


def test_generic_tracks_are_grouped_by_parent_folder():
    first = parse_audio_path(r"Z:\Batman\Batman - Folge 01 - No Man's Land\01 - Niemandsland\Track 01.mp3")
    second = parse_audio_path(r"Z:\Batman\Batman - Folge 01 - No Man's Land\01 - Niemandsland\Track 02.mp3")
    assert first and second
    assert first.episode_key == second.episode_key
    assert first.track_number == 1
    assert first.episode_number == "001"
    assert first.episode_title == "Niemandsland"


def test_cover_priority_and_folder_mapping():
    lines = [
        r"Z:\ALF (Karussell 1988 - 1991)\folder.jpg",
        r"Z:\ALF (Karussell 1988 - 1991)\cover.jpg",
        r"Z:\ALF (Karussell 1988 - 1991)\Alf\01\front.jpg",
    ]
    series, folders = find_covers(lines)
    assert series["ALF"].lower().endswith("cover.jpg")
    assert folders[r"z:\alf (karussell 1988 - 1991)\alf\01"].lower().endswith("front.jpg")

def test_alf_sides_are_grouped_as_one_episode():
    from app.parser import parse_audio_path
    side_a = parse_audio_path(r'Z:\ALF (Karussell 1988 - 1991)\Alf\01a Hallo, da bin ich.mp3')
    side_b = parse_audio_path(r'Z:\ALF (Karussell 1988 - 1991)\Alf\01b Die Nacht, in der die Pizza kam.mp3')
    assert side_a is not None and side_b is not None
    assert side_a.episode_key == side_b.episode_key
    assert side_a.episode_number == side_b.episode_number == '001'
    assert side_a.part_label == 'Seite A'
    assert side_b.part_label == 'Seite B'
    assert side_a.track_title == 'Hallo, da bin ich'


def test_part_and_cd_patterns_are_grouped():
    from app.parser import parse_audio_path
    part1 = parse_audio_path(r'Z:\Testserie\Folge 007 Teil 1 - Anfang.mp3')
    part2 = parse_audio_path(r'Z:\Testserie\Folge 007 Teil 2 - Ende.mp3')
    assert part1 is not None and part2 is not None
    assert part1.episode_key == part2.episode_key
    assert part1.episode_number == '007'
    assert part1.part_label == 'Teil 1'
