
import json
import re
from datetime import datetime

from main import filter_screenings, filter_no_tmdb
from scrapers.base import Screening
from scrapers.filmrausch import _clean_movie_title


class TestFilterScreenings:
    """Tests for the title filter logic."""

    def _make_screening(self, title: str) -> Screening:
        return Screening(
            cinema_name="Test",
            movie_title=title,
            date=datetime(2026, 5, 20, 20, 0),
        )

    def test_no_filters_returns_all(self):
        screenings = [
            self._make_screening("Film A"),
            self._make_screening("Film B"),
        ]
        result = filter_screenings(screenings, [])
        assert len(result) == 2

    def test_filters_out_matching_titles(self):
        screenings = [
            self._make_screening("Film A"),
            self._make_screening("Horror Night"),
            self._make_screening("Film B"),
        ]
        result = filter_screenings(screenings, ["Horror"])
        assert len(result) == 2
        assert all("Horror" not in s.movie_title for s in result)

    def test_case_insensitive_filter(self):
        screenings = [
            self._make_screening("Film A"),
            self._make_screening("HORROR NIGHT"),
            self._make_screening("Film B"),
        ]
        result = filter_screenings(screenings, ["horror"])
        assert len(result) == 2

    def test_multiple_filters_any_match(self):
        screenings = [
            self._make_screening("Horror Night"),
            self._make_screening("Comedy Gold"),
            self._make_screening("Film B"),
        ]
        result = filter_screenings(screenings, ["Horror", "Comedy"])
        assert len(result) == 1
        assert result[0].movie_title == "Film B"

    def test_empty_title_not_filtered(self):
        screenings = [self._make_screening("")]
        result = filter_screenings(screenings, [])
        assert len(result) == 1


class TestFilmrauschCleanTitle:
    def test_regular_title_unchanged(self):
        assert _clean_movie_title("TOP GUN") == "TOP GUN"
        assert _clean_movie_title("ROYA") == "ROYA"

    def test_strips_special_prefix(self):
        assert _clean_movie_title("SPECIAL: Klimareihe: EARTH'S GREATEST ENEMY") == "EARTH'S GREATEST ENEMY"

    def test_strips_open_air_prefix(self):
        result = _clean_movie_title("SPECIAL: OPEN AIR: REEL LOVE: BRIDGET JONES - SCHOKOLADE ZUM FRÜHSTÜCK")
        assert result == "BRIDGET JONES - SCHOKOLADE ZUM FRÜHSTÜCK"

    def test_strips_offene_leinwand(self):
        assert _clean_movie_title("SPECIAL: OFFENE LEINWAND: BABA KUSH") == "BABA KUSH"

    def test_strips_mondo_video(self):
        result = _clean_movie_title("SPECIAL: Mondo Video II: STORY OF RICKY (DF) & MEN BEHIND THE SUN")
        assert result == "STORY OF RICKY (DF) & MEN BEHIND THE SUN"


class TestFilmrauschJsonParsing:
    def test_parse_embedded_json(self, filmrausch_embedded_json):
        match = re.search(r"var filmrausch_php_vars\s*=\s*({.*?});", filmrausch_embedded_json, re.DOTALL)
        assert match is not None
        data = json.loads(match.group(1))
        cached = data.get("cached_data", {})
        shows = cached.get("shows", [])
        movies = cached.get("movies", {})
        assert len(shows) == 2
        assert shows[0]["name"] == "TOP GUN"
        assert shows[0]["beginning"]["isoFull"] == "2026-06-01T20:15:00+02:00"
        assert movies["101"]["title_orig"] == "Top Gun"
        assert movies["102"]["title_orig"] == "EARTH'S GREATEST ENEMY"

    def test_clean_title_after_json_parse(self, filmrausch_embedded_json):
        match = re.search(r"var filmrausch_php_vars\s*=\s*({.*?});", filmrausch_embedded_json, re.DOTALL)
        data = json.loads(match.group(1))
        shows = data["cached_data"]["shows"]
        special_show = shows[1]
        cleaned = _clean_movie_title(special_show["name"])
        assert cleaned == "EARTH'S GREATEST ENEMY"


class TestFilterNoTmdb:
    """Tests for the TMDB filter logic."""

    def _make_screening(self, tmdb_url=None) -> Screening:
        return Screening(
            cinema_name="Test",
            movie_title="Film",
            date=datetime(2026, 5, 20, 20, 0),
            tmdb_url=tmdb_url,
        )

    def test_keeps_screenings_with_tmdb_url(self):
        screenings = [self._make_screening("https://www.themoviedb.org/movie/1")]
        result = filter_no_tmdb(screenings)
        assert len(result) == 1

    def test_removes_screenings_without_tmdb_url(self):
        screenings = [self._make_screening(None), self._make_screening("")]
        result = filter_no_tmdb(screenings)
        assert len(result) == 0

    def test_mixed_results(self):
        screenings = [
            self._make_screening("https://www.themoviedb.org/movie/1"),
            self._make_screening(None),
            self._make_screening("https://www.themoviedb.org/movie/2"),
        ]
        result = filter_no_tmdb(screenings)
        assert len(result) == 2


class TestNewFlags:
    """Tests for the new-screening detection and snapshot history."""

    def _make_screening(
        self, title="Jaws", cinema="Babylon", date=None, venue=None,
    ) -> Screening:
        return Screening(
            cinema_name=cinema,
            movie_title=title,
            date=date or datetime(2026, 10, 10, 20, 15),
            year=1975,
            venue_name=venue,
        )

    def test_screening_key_uses_venue(self):
        from main import screening_key

        a = self._make_screening(venue="Freiluftbühne")
        b = self._make_screening(venue="Anderer Ort")
        assert screening_key(a) != screening_key(b)
        c = self._make_screening()
        d = self._make_screening()
        assert screening_key(c) == screening_key(d)

    def test_apply_new_flags_empty_baseline_marks_nothing(self):
        from main import apply_new_flags

        screenings = [self._make_screening()]
        apply_new_flags(screenings, set())
        assert screenings[0].is_new is False

    def test_apply_new_flags(self):
        from main import apply_new_flags, screening_key

        known = self._make_screening()
        new_date = self._make_screening(date=datetime(2026, 10, 11, 20, 15))
        new_cinema = self._make_screening(cinema="Zoo Palast")
        screenings = [known, new_date, new_cinema]
        apply_new_flags(screenings, {screening_key(known)})
        assert known.is_new is False
        assert new_date.is_new is True
        assert new_cinema.is_new is True

    def test_snapshot_roundtrip_and_rotation(self, tmp_path, monkeypatch):
        import main
        from main import load_baseline_keys, screening_key

        monkeypatch.setattr(main, "SNAPSHOT_DIR", tmp_path)
        assert load_baseline_keys("2026-10-08") == set()

        ancient = [self._make_screening("Jaws 0")]
        main.save_snapshot(ancient, "2026-09-24")
        assert (tmp_path / "screenings_2026-09-24.json").exists()

        old = [self._make_screening()]
        main.save_snapshot(old, "2026-10-02")

        current = [self._make_screening(), self._make_screening("Jaws 2")]
        main.save_snapshot(current, "2026-10-07")

        # Baseline = union of snapshots within the highlight window
        # (2026-09-24 is too old for the 7-day window, 2026-10-02 fits)
        assert load_baseline_keys("2026-10-07") == {
            screening_key(s) for s in old
        }

        main.save_snapshot(current, "2026-10-08")

        # 14-day-old snapshot pruned, younger ones kept
        assert not (tmp_path / "screenings_2026-09-24.json").exists()
        assert (tmp_path / "screenings_2026-10-07.json").exists()
        assert (tmp_path / "screenings_2026-10-08.json").exists()

        baseline = load_baseline_keys("2026-10-08")
        assert baseline == {screening_key(s) for s in old + current}

    def test_baseline_window_keeps_week_old_items_known(self, tmp_path, monkeypatch):
        import main
        from main import apply_new_flags, load_baseline_keys

        monkeypatch.setattr(main, "SNAPSHOT_DIR", tmp_path)
        week_old = [self._make_screening("Jaws 3")]
        main.save_snapshot(week_old, "2026-10-03")  # age 7 on 2026-10-10
        main.save_snapshot([self._make_screening()], "2026-10-09")

        screenings = [self._make_screening("Jaws 3"), self._make_screening("Jaws 4")]
        apply_new_flags(screenings, load_baseline_keys("2026-10-10"))
        assert screenings[0].is_new is False  # seen 7 days ago: still known
        assert screenings[1].is_new is True  # never seen: new

    def test_baseline_window_expires_after_seven_days(self, tmp_path, monkeypatch):
        import main
        from main import apply_new_flags, load_baseline_keys

        monkeypatch.setattr(main, "SNAPSHOT_DIR", tmp_path)
        main.save_snapshot([self._make_screening("Jaws 3")], "2026-10-02")  # age 8
        main.save_snapshot([self._make_screening("Jaws 2")], "2026-10-09")

        screenings = [self._make_screening("Jaws 3"), self._make_screening("Jaws 2")]
        apply_new_flags(screenings, load_baseline_keys("2026-10-10"))
        assert screenings[0].is_new is True  # outside window: new again
        assert screenings[1].is_new is False  # inside window: known

    def test_baseline_tolerates_missing_days(self, tmp_path, monkeypatch):
        import main
        from main import load_baseline_keys, screening_key

        monkeypatch.setattr(main, "SNAPSHOT_DIR", tmp_path)
        old = [self._make_screening()]
        main.save_snapshot(old, "2026-10-05")  # gap: no 10-06..10-09 snapshots
        assert load_baseline_keys("2026-10-10") == {
            screening_key(s) for s in old
        }

    def test_baseline_custom_window(self, tmp_path, monkeypatch):
        import main
        from main import load_baseline_keys, screening_key

        monkeypatch.setattr(main, "SNAPSHOT_DIR", tmp_path)
        old = [self._make_screening()]
        main.save_snapshot(old, "2026-10-05")
        assert load_baseline_keys("2026-10-10", window_days=3) == set()
        assert load_baseline_keys("2026-10-10", window_days=7) == {
            screening_key(s) for s in old
        }

    def test_baseline_ignores_today_and_invalid_dates(self, tmp_path, monkeypatch):
        import main
        from main import load_baseline_keys

        monkeypatch.setattr(main, "SNAPSHOT_DIR", tmp_path)
        main.save_snapshot([self._make_screening()], "2026-10-10")
        assert load_baseline_keys("2026-10-10") == set()  # today's own: excluded
        assert load_baseline_keys("not-a-date") == set()


class TestBabylonYearExtraction:
    """Title-borne years must not be mistaken for production years."""

    INTRO = (
        "Clockwork Kubrick: 2001: A Space Odyssey [OmU], "
        "GB USA 1968, R: Stanley Kubrick mit Keir Dullea, 147 Min"
    )

    def test_title_year_would_win_without_strip(self):
        from scrapers.babylon import extract_production_year

        assert extract_production_year(self.INTRO) == 2001

    def test_title_year_removed_yields_real_year(self):
        from scrapers.babylon import extract_production_year, strip_title_from_intro

        cleaned = strip_title_from_intro(self.INTRO, "2001: A Space Odyssey [OmU]")
        assert extract_production_year(cleaned) == 1968

    def test_strip_handles_non_breaking_space(self):
        from scrapers.babylon import extract_production_year, strip_title_from_intro

        intro = self.INTRO.replace("Odyssey [OmU]", "Odyssey\xa0[OmU]")
        cleaned = strip_title_from_intro(intro, "2001: A Space Odyssey [OmU]")
        assert extract_production_year(cleaned) == 1968

    def test_comma_year_still_preferred(self):
        from scrapers.babylon import extract_production_year

        assert extract_production_year("Der Name, 1972, R: X, 120 Min") == 1972

    def test_fallback_skips_runtime_year(self):
        from scrapers.babylon import extract_production_year

        assert extract_production_year("Film GB USA 1968 R: X 1999 Min") == 1968
        assert extract_production_year("Film 1999 Min, R: X") is None


class TestBestOfCinemaLinkFilter:
    """Movie-link detection: exclusion list only, no character heuristic.

    The old "_" -or-digit heuristic silently dropped plain slugs like
    /drive, so that movie never made it into the newsletter.
    """

    def _scraper(self):
        from scrapers.bestofcinema import BestOfCinemaScraper

        return BestOfCinemaScraper(
            cinema_name="Best of Cinema", url="https://www.bestofcinema.de/"
        )

    def test_plain_slug_link_accepted(self):
        assert self._scraper()._is_movie_link("/drive")

    def test_underscored_slug_accepted(self):
        assert self._scraper()._is_movie_link("/bang_boom_bang-ein_todsicheres_ding")

    def test_numeric_slug_accepted(self):
        assert self._scraper()._is_movie_link("/legend_10398")

    def test_excluded_paths_rejected(self):
        scraper = self._scraper()
        for href in [
            "/",
            "/index.html",
            "/kinobetreiber",
            "/bisherige_filme",
            "/impressum",
            "/datenschutz",
        ]:
            assert scraper._is_movie_link(href) is False, href

    def test_anchors_and_protocol_relative_rejected(self):
        scraper = self._scraper()
        assert scraper._is_movie_link("/city_of_god#kinofinder") is False
        assert scraper._is_movie_link("//assets.pinterest.com/x") is False
