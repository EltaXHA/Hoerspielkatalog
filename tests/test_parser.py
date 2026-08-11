from app.parser import cover_name_rank, decode_directory_list, find_covers, parse_audio_path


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


def test_series_prefix_number_and_space_is_recognized():
    item = parse_audio_path(r"Z:\Asterix Karussell\Asterix - 01  der Gallier.mp3")
    assert item is not None
    assert item.episode_number == "001"
    assert item.episode_title == "der Gallier"
    assert item.recognition_status == "recognized"


def test_series_prefix_number_without_separator_is_recognized():
    item = parse_audio_path(r"Z:\Carrera (Teldec 1987)\Carrera 01 Carrera am Start.mp3")
    assert item is not None
    assert item.episode_number == "001"
    assert item.episode_title == "Carrera am Start"
    assert item.recognition_status == "recognized"


def test_pizzabande_europa_prefix_is_recognized():
    item = parse_audio_path(
        r"Z:\Die Pizzabande (EUROPA)\Pizza-Bande - E01 - Kakerlaken im Salat.mp3"
    )
    assert item is not None
    assert item.episode_number == "001"
    assert item.episode_title == "Kakerlaken im Salat"


def test_pizzabande_schneider_prefix_stays_separate_from_europa_numbers():
    item = parse_audio_path(
        r"Z:\Die Pizzabande (EUROPA)\Pizza-Bande - S01 - Ein Hai sitzt auf dem Trockenen.mp3"
    )
    assert item is not None
    assert item.episode_number is None


def test_number_with_attached_cd_suffix_is_recognized():
    item = parse_audio_path(
        r"Z:\Hexe Schrumpeldei (EUROPA)\Hexe Schrumpeldei 001CD - Die Hexe Schrumpeldei.mp3"
    )
    assert item is not None
    assert item.episode_number == "001"
    assert item.episode_title == "Die Hexe Schrumpeldei"


def test_trailing_track_numbers_in_named_album_folder_are_grouped():
    first = parse_audio_path(
        r"Z:\MARVEL\The Avengers - Age of Ultron (Das Original-Hörspiel zum Film)\The Avengers - Avengers of Ultron - 01.mp3"
    )
    second = parse_audio_path(
        r"Z:\MARVEL\The Avengers - Age of Ultron (Das Original-Hörspiel zum Film)\The Avengers - Avengers of Ultron - 02.mp3"
    )
    assert first and second
    assert first.episode_key == second.episode_key
    assert first.episode_number is second.episode_number is None
    assert first.episode_title == second.episode_title == (
        "The Avengers - Age of Ultron (Das Original-Hörspiel zum Film)"
    )
    assert (first.track_number, second.track_number) == (1, 2)
    assert first.recognition_status == "recognized"


def test_numbered_chapters_in_named_album_folder_are_grouped():
    first = parse_audio_path(
        r"Z:\MARVEL\MARVEL Avengers - Black Panther (Dein Superhelden-Abenteuer als Hörspiel)\01 - Kapitel 01_ Black Panther.mp3"
    )
    second = parse_audio_path(
        r"Z:\MARVEL\MARVEL Avengers - Black Panther (Dein Superhelden-Abenteuer als Hörspiel)\02 - Kapitel 02_ Black Panther.mp3"
    )
    assert first and second
    assert first.episode_key == second.episode_key
    assert first.episode_number is second.episode_number is None
    assert first.episode_title == second.episode_title == (
        "MARVEL Avengers - Black Panther (Dein Superhelden-Abenteuer als Hörspiel)"
    )
    assert (first.track_number, second.track_number) == (1, 2)


def test_numbered_parts_in_named_album_folder_are_grouped():
    first = parse_audio_path(
        r"Z:\MARVEL\The Avengers (Das Original-Hörspiel zum Film)\01 - The Avengers_Teil 01.mp3"
    )
    second = parse_audio_path(
        r"Z:\MARVEL\The Avengers (Das Original-Hörspiel zum Film)\02 - The Avengers_Teil 02.mp3"
    )
    assert first and second
    assert first.episode_key == second.episode_key
    assert first.episode_title == second.episode_title == (
        "The Avengers (Das Original-Hörspiel zum Film)"
    )
    assert (first.track_number, second.track_number) == (1, 2)


def test_numbered_single_files_directly_in_series_folder_stay_separate():
    first = parse_audio_path(r"Z:\Testserie\Abenteuer - 01.mp3")
    second = parse_audio_path(r"Z:\Testserie\Abenteuer - 02.mp3")
    assert first and second
    assert first.episode_key != second.episode_key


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


def test_varied_front_covers_are_detected_but_back_covers_are_ignored():
    lines = [
        r"Z:\TKKG\Folge 117\TKKG (117) Cover-Back.jpg",
        r"Z:\TKKG\Folge 117\TKKG (117) Cover-Front.jpg",
        r"Z:\TKKG\Folge 118\Folge 118.png",
    ]
    _, folders = find_covers(lines)
    assert folders[r"z:\tkkg\folge 117"].endswith('Cover-Front.jpg')
    assert folders[r"z:\tkkg\folge 118"].endswith('Folge 118.png')
    assert cover_name_rank('Rückseite.jpg') is None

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


def test_numbered_cd_tracks_use_episode_folder_not_track_number():
    first = parse_audio_path(r'Z:\Die drei Fragezeichen (EUROPA)\001 - 050\002 - Der Phantomsee\CD\01.-.Die.Seemannstruhe.mp3')
    second = parse_audio_path(r'Z:\Die drei Fragezeichen (EUROPA)\001 - 050\002 - Der Phantomsee\CD\02.-.Ein.Zettel.mp3')
    assert first and second
    assert first.episode_number == second.episode_number == '002'
    assert first.episode_title == second.episode_title == 'Der Phantomsee'
    assert first.episode_key == second.episode_key
    assert (first.track_number, second.track_number) == (1, 2)


def test_prefixed_track_names_use_episode_folder():
    first = parse_audio_path(r'Z:\TKKG CD Rip\TKKG 001 - Die Jagd nach den Millionendieben\TKKG - 001 - Track 01 - Tarzan sieht die Bilderdiebe.mp3')
    second = parse_audio_path(r'Z:\TKKG CD Rip\TKKG 001 - Die Jagd nach den Millionendieben\TKKG - 001 - Track 02 - Der Jaguar.mp3')
    assert first and second
    assert first.episode_number == second.episode_number == '001'
    assert first.episode_key == second.episode_key
    assert (first.track_number, second.track_number) == (1, 2)


def test_explicit_episode_parts_ignore_leading_collection_track_number():
    first = parse_audio_path(r'Z:\Sherlock Holmes\Sammlung\035 - Folge 12_ Panoptikum, Teil 1.mp3')
    second = parse_audio_path(r'Z:\Sherlock Holmes\Sammlung\036 - Folge 12_ Panoptikum, Teil 2.mp3')
    assert first and second
    assert first.episode_number == second.episode_number == '012'
    assert first.episode_key == second.episode_key
    assert first.episode_title == second.episode_title == 'Panoptikum'
    assert (first.part_label, second.part_label) == ('Teil 1', 'Teil 2')


def test_sherlock_fall_parts_are_grouped_despite_collection_track_numbers():
    first = parse_audio_path(
        r'Z:\Sherlock Holmes\Sherlock Holmes - Die alten Fälle (Reloaded)_ Ultimative Sammlung Volume 1\001 - Fall 1_ Das Haus bei den Blutbuchen, Teil 1.mp3'
    )
    second = parse_audio_path(
        r'Z:\Sherlock Holmes\Sherlock Holmes - Die alten Fälle (Reloaded)_ Ultimative Sammlung Volume 1\002 - Fall 1_ Das Haus bei den Blutbuchen, Teil 2.mp3'
    )
    assert first and second
    assert first.episode_number == second.episode_number == '001'
    assert first.episode_key == second.episode_key
    assert first.episode_title == second.episode_title == 'Das Haus bei den Blutbuchen'
    assert (first.track_number, second.track_number) == (1, 2)


def test_sherlock_lettered_europa_episodes_are_not_merged_as_sides():
    first = parse_audio_path(
        r'Z:\Sherlock Holmes (EUROPA)\CD-Version\Sherlock Holmes 003A - Im Dienste ihrer Majestät.mp3'
    )
    second = parse_audio_path(
        r'Z:\Sherlock Holmes (EUROPA)\CD-Version\Sherlock Holmes 003B - Das Familienritual.mp3'
    )
    assert first and second
    assert first.episode_key != second.episode_key


def test_prefixed_van_dusen_fall_parts_are_grouped():
    first = parse_audio_path(
        r'Z:\Professor van Dusen\Professor van Dusen - Die neuen Fälle_ Ultimative Sammlung Volume 1\001. Professor van Dusen - Die neuen Fälle, Fall 1_ Professor van Dusen im Spukhaus, Teil 1.mp3'
    )
    second = parse_audio_path(
        r'Z:\Professor van Dusen\Professor van Dusen - Die neuen Fälle_ Ultimative Sammlung Volume 1\002. Professor van Dusen - Die neuen Fälle, Fall 1_ Professor van Dusen im Spukhaus, Teil 2.mp3'
    )
    next_fall = parse_audio_path(
        r'Z:\Professor van Dusen\Professor van Dusen - Die neuen Fälle_ Ultimative Sammlung Volume 1\030. Professor van Dusen - Die neuen Fälle, Fall 2_ Stimmen aus dem Jenseits, Teil 1.mp3'
    )
    assert first and second and next_fall
    assert first.episode_number == second.episode_number == '001'
    assert first.episode_title == second.episode_title == 'Professor van Dusen im Spukhaus'
    assert first.episode_key == second.episode_key
    assert (first.track_number, second.track_number) == (1, 2)
    assert next_fall.episode_number == '002'
    assert next_fall.episode_key != first.episode_key


def test_episode_folder_wins_over_titles_after_embedded_track_numbers():
    first = parse_audio_path(
        r'Z:\TKKG CD Rip\TKKG 117 - Im Schloss der schlafenden Vampire\TKKG - Im Schloss der schlafenden Vampire - 01 - Auftrag für den Brandstifter.mp3'
    )
    second = parse_audio_path(
        r'Z:\TKKG CD Rip\TKKG 117 - Im Schloss der schlafenden Vampire\TKKG - Im Schloss der schlafenden Vampire - 02 - Kidnapping - ganz aus Versehen.mp3'
    )
    assert first and second
    assert first.episode_number == second.episode_number == '117'
    assert first.episode_title == second.episode_title == 'Im Schloss der schlafenden Vampire'
    assert first.episode_key == second.episode_key
    assert (first.track_number, second.track_number) == (1, 2)
    assert first.track_title == 'Auftrag für den Brandstifter'


def test_single_episode_file_inside_folder_is_not_mistaken_for_track():
    item = parse_audio_path(
        r'Z:\TKKG CD Rip\TKKG 117 - Im Schloss der schlafenden Vampire\TKKG - 117 - Im Schloss der schlafenden Vampire.mp3'
    )
    assert item
    assert item.episode_number == '117'
    assert item.track_number is None


def test_special_folder_groups_numbered_files_as_one_unnumbered_episode():
    first = parse_audio_path(
        r'Z:\TKKG CD Rip\TKKG - Special Folgen\TKKG - Schatten aus der Unterwelt - das Live-Album\01. TKKG - Schatten aus der Unterwelt - Live (Teil 01).mp3'
    )
    second = parse_audio_path(
        r'Z:\TKKG CD Rip\TKKG - Special Folgen\TKKG - Schatten aus der Unterwelt - das Live-Album\02. TKKG - Schatten aus der Unterwelt - Live (Titelmusik lang).mp3'
    )
    assert first and second
    assert first.episode_number is second.episode_number is None
    assert first.episode_title == second.episode_title == 'Schatten aus der Unterwelt - das Live-Album'
    assert first.episode_key == second.episode_key
    assert (first.track_number, second.track_number) == (1, 2)


def test_parenthesized_track_numbers_use_numbered_episode_folder():
    first = parse_audio_path(
        r'Z:\TKKG CD Rip\TKKG 181 - Der Vertauschte Koffer\(01) [TKKG] Eine Zugfahrt mit Beule.mp3'
    )
    second = parse_audio_path(
        r'Z:\TKKG CD Rip\TKKG 181 - Der Vertauschte Koffer\(02) [TKKG] Schweizer Käsefondue.mp3'
    )
    assert first and second
    assert first.episode_number == second.episode_number == '181'
    assert first.episode_title == second.episode_title == 'Der Vertauschte Koffer'
    assert first.episode_key == second.episode_key
    assert (first.track_number, second.track_number) == (1, 2)


def test_repeated_episode_number_before_chapter_title_groups_by_folder():
    first = parse_audio_path(
        r'Z:\TKKG CD Rip\TKKG 041 - Heißes Gold im Silbersee\TKKG - Heißes Gold im Silbersee - 41 - Gestohlene Bibel.mp3'
    )
    second = parse_audio_path(
        r'Z:\TKKG CD Rip\TKKG 041 - Heißes Gold im Silbersee\TKKG - Heißes Gold im Silbersee - 41 - Leere Spukbude.mp3'
    )
    assert first and second
    assert first.episode_number == second.episode_number == '041'
    assert first.episode_title == second.episode_title == 'Heißes Gold im Silbersee'
    assert first.episode_key == second.episode_key
    assert first.track_number is second.track_number is None
    assert first.track_title == 'Gestohlene Bibel'


def test_complete_file_in_numbered_folder_uses_folder_episode_number():
    item = parse_audio_path(
        r'Z:\TKKG CD Rip\TKKG 191 - Nord-Nordwest zum Hexenplatz\TKKG - 191 Nord-Nordwest zum Hexenplatz.mp3'
    )
    assert item
    assert item.episode_number == '191'
    assert item.episode_title == 'Nord-Nordwest zum Hexenplatz'


def test_fake_episode_zero_inside_special_folder_remains_special():
    item = parse_audio_path(
        r'Z:\TKKG CD Rip\TKKG - Special Folgen\X07 - Drachenauge\TKKG - Folge 000 - Drachenauge.mp3'
    )
    assert item
    assert item.episode_number is None
    assert item.episode_title == 'X07 - Drachenauge'
