import logging
import re
from datetime import datetime

from scrapers.base import BaseScraper, Screening

logger = logging.getLogger(__name__)


def parse_boc_date(date_str: str | None) -> datetime | None:
    """Parse a Best of Cinema subpage date like '01.06.27' or '05.01.2027'.

    The site switched from 4-digit to 2-digit years; both are accepted,
    2-digit years resolve to 2000+ (event screenings are current/future).
    Returns None when unparseable — callers must skip the movie, never
    fabricate a date (a datetime.now() fallback once made every entry
    permanently "new": screening keys carry the scrape timestamp).
    """
    if not date_str:
        return None
    match = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{2,4})", date_str)
    if not match:
        return None
    day, month, year = (int(part) for part in match.groups())
    if year < 100:
        year += 2000
    try:
        return datetime(year, month, day)
    except ValueError:
        return None


class BestOfCinemaScraper(BaseScraper):
    def __init__(
        self,
        cinema_name: str,
        url: str,
    ):
        super().__init__(cinema_name, url)

    async def get_screenings(self) -> list[Screening]:
        soup = await self.fetch_page(self.url)
        screenings = []

        movie_links = []
        for link in soup.select("a[href^='/']"):
            href = link.get("href", "")
            if href and self._is_movie_link(href):
                full_url = f"https://www.bestofcinema.de{href}"
                if full_url not in movie_links:
                    movie_links.append(full_url)

        for movie_url in movie_links:
            movie_data = await self._fetch_movie_info(movie_url)
            if not movie_data:
                continue

            movie_title, year, poster_url, screening_date, bocruntime = movie_data[:5]

            screenings.append(
                Screening(
                    cinema_name=self.cinema_name,
                    movie_title=movie_title,
                    date=screening_date,
                    url=movie_url,
                    poster_url=poster_url,
                    runtime=bocruntime,
                    production_year=year,
                )
            )

        return screenings

    def _is_movie_link(self, href: str) -> bool:
        if "#" in href:
            return False
        if href.startswith("//"):
            return False
        if href.startswith("/kinobetreiber"):
            return False
        if href.startswith("/bisherige_filme"):
            return False
        if href.startswith("/impressum"):
            return False
        if href.startswith("/datenschutz"):
            return False
        if href in ["/", "/index.html"]:
            return False
        # No character heuristic here: plain slugs like "/drive" are real
        # movies. Junk links die later on the missing-date skip.
        return True

    async def _fetch_movie_info(self, url: str):
        soup = await self.fetch_page(url)
        if not soup:
            return None

        title_elem = soup.select_one("h1")
        if not title_elem:
            return None

        movie_title = title_elem.get_text(strip=True)

        page_text = soup.get_text()
        year = None
        year_match = re.search(r"Produktionsjahr:\s*(\d{4})", page_text)
        if year_match:
            year = int(year_match.group(1))

        runtime = 0
        runtime_match = re.search(r"Lauflänge\s*(\d+)\s*min", page_text, re.IGNORECASE)
        if runtime_match:
            runtime = int(runtime_match.group(1))

        poster_url = None
        poster_img = soup.select_one(".detail_cover img")
        if poster_img:
            poster_url = poster_img.get("data-src") or poster_img.get("src")

        date_elem = soup.select_one(".detail_headline p b")
        date_str = date_elem.get_text(strip=True) if date_elem else None

        screening_date = parse_boc_date(date_str)
        if not screening_date:
            logger.warning(
                f"Best of Cinema: no parseable date ({date_str!r}) for {url}, skipping"
            )
            return None

        return movie_title, year, poster_url, screening_date, runtime
