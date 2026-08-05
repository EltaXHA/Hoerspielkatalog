import httpx
import pytest

from app.online_covers import (download_discogs_cover, download_online_cover,
                               search_discogs_covers, search_online_covers)


def test_musicbrainz_cover_results_only_include_available_front_art():
    def handler(request):
        return httpx.Response(200, json={'releases': [
            {'id': '11111111-1111-1111-1111-111111111111', 'title': 'Folge 1',
             'date': '1990', 'artist-credit': [{'name': 'Testserie'}],
             'cover-art-archive': {'front': True}},
            {'id': '22222222-2222-2222-2222-222222222222', 'title': 'Ohne Cover',
             'cover-art-archive': {'front': False}},
        ]})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        results = search_online_covers('Testserie Folge 1', client=client)
    assert len(results) == 1
    assert results[0].title == 'Folge 1'
    assert results[0].image_url.endswith('/front-250')


def test_download_rejects_non_image_response():
    with httpx.Client(transport=httpx.MockTransport(
            lambda request: httpx.Response(200, content=b'kein bild',
                                           headers={'content-type': 'text/plain'}))) as client:
        with pytest.raises(ValueError):
            download_online_cover('11111111-1111-1111-1111-111111111111', client=client)


def test_discogs_search_returns_release_cover_and_attribution_url():
    def handler(request):
        assert request.headers['authorization'] == 'Discogs token=geheim'
        return httpx.Response(200, json={'results': [{
            'id': 1234, 'title': 'TKKG - Testfolge', 'year': 1985,
            'cover_image': 'https://img.discogs.test/cover.jpg',
        }]})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        results = search_discogs_covers('TKKG Testfolge', 'geheim', client=client)
    assert len(results) == 1
    assert results[0].provider == 'discogs'
    assert results[0].title == 'Testfolge'
    assert results[0].source_url == 'https://www.discogs.com/release/1234'


def test_discogs_download_resolves_primary_release_image():
    def handler(request):
        if request.url.path == '/releases/1234':
            return httpx.Response(200, json={'images': [
                {'type': 'secondary', 'uri': 'https://img.discogs.test/back.jpg'},
                {'type': 'primary', 'uri': 'https://img.discogs.test/front.jpg'},
            ]})
        assert str(request.url) == 'https://img.discogs.test/front.jpg'
        return httpx.Response(200, content=b'bilddaten',
                              headers={'content-type': 'image/jpeg'})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert download_discogs_cover(1234, 'geheim', client=client) == b'bilddaten'
