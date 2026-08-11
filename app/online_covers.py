from __future__ import annotations

from dataclasses import dataclass

import httpx


USER_AGENT = 'Hoerspielarchiv/0.5 (local personal archive)'
MAX_COVER_BYTES = 10 * 1024 * 1024


@dataclass(slots=True)
class OnlineCoverSuggestion:
    provider: str
    release_id: str
    title: str
    artist: str
    date: str | None
    image_url: str
    source_url: str


def _client(token: str | None = None) -> httpx.Client:
    headers = {'User-Agent': USER_AGENT}
    if token:
        headers['Authorization'] = f'Discogs token={token}'
    return httpx.Client(timeout=15, follow_redirects=True, headers=headers)


def search_discogs_covers(query: str, token: str, client: httpx.Client | None = None,
                          limit: int = 12) -> list[OnlineCoverSuggestion]:
    own_client = client is None
    client = client or _client(token)
    try:
        response = client.get('https://api.discogs.com/database/search', params={
            'q': query.strip(), 'type': 'release', 'per_page': limit,
        }, headers={'Authorization': f'Discogs token={token}', 'User-Agent': USER_AGENT})
        response.raise_for_status()
        results = []
        for release in response.json().get('results', []):
            image_url = release.get('cover_image') or release.get('thumb')
            release_id = release.get('id')
            if not image_url or not release_id:
                continue
            title = release.get('title') or 'Unbekannter Titel'
            artist, separator, release_title = title.partition(' - ')
            results.append(OnlineCoverSuggestion(
                provider='discogs', release_id=str(release_id),
                title=release_title if separator else title,
                artist=artist if separator else 'Interpret unbekannt',
                date=str(release.get('year')) if release.get('year') else None,
                image_url=image_url,
                source_url=f'https://www.discogs.com/release/{release_id}',
            ))
        return results
    finally:
        if own_client:
            client.close()


def search_online_covers(query: str, client: httpx.Client | None = None,
                         limit: int = 8) -> list[OnlineCoverSuggestion]:
    own_client = client is None
    client = client or _client()
    try:
        response = client.get('https://musicbrainz.org/ws/2/release/', params={
            'query': query.strip(), 'fmt': 'json', 'limit': limit,
        })
        response.raise_for_status()
        results = []
        for release in response.json().get('releases', []):
            if not release.get('cover-art-archive', {}).get('front'):
                continue
            release_id = release.get('id')
            if not release_id:
                continue
            artist = ', '.join(item.get('name', '') for item in release.get('artist-credit', [])
                               if isinstance(item, dict))
            results.append(OnlineCoverSuggestion(
                provider='musicbrainz', release_id=release_id,
                title=release.get('title') or 'Unbekannter Titel',
                artist=artist or 'Interpret unbekannt', date=release.get('date'),
                image_url=f'https://coverartarchive.org/release/{release_id}/front-250',
                source_url=f'https://musicbrainz.org/release/{release_id}',
            ))
        return results
    finally:
        if own_client:
            client.close()


def _validated_image(response: httpx.Response) -> bytes:
    response.raise_for_status()
    data = response.content
    if (not response.headers.get('content-type', '').casefold().startswith('image/')
            or not data or len(data) > MAX_COVER_BYTES):
        raise ValueError('Die Coverdatei ist ungültig oder zu groß.')
    return data


def download_online_cover(release_id: str, client: httpx.Client | None = None) -> bytes:
    own_client = client is None
    client = client or _client()
    try:
        return _validated_image(client.get(
            f'https://coverartarchive.org/release/{release_id}/front-500'))
    finally:
        if own_client:
            client.close()


def download_discogs_cover(release_id: int, token: str,
                           client: httpx.Client | None = None) -> bytes:
    own_client = client is None
    client = client or _client(token)
    try:
        headers = {'Authorization': f'Discogs token={token}', 'User-Agent': USER_AGENT}
        release = client.get(f'https://api.discogs.com/releases/{release_id}',
                             headers=headers)
        release.raise_for_status()
        images = release.json().get('images', [])
        primary = next((item for item in images if item.get('type') == 'primary'),
                       images[0] if images else None)
        if not primary or not primary.get('uri'):
            raise ValueError('Diese Discogs-Veröffentlichung besitzt kein Cover.')
        return _validated_image(client.get(primary['uri'], headers=headers))
    finally:
        if own_client:
            client.close()
