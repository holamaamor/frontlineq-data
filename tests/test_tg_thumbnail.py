"""Offline tests for public Telegram post previews. Run from the repository root."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import call, patch
from urllib.parse import quote

from tools import tg_thumbnail as tg


POST = 'https://t.me/Example/123'
CDN = 'https://cdn1.cdn-telegram.org/'


class PublicPostTests(unittest.TestCase):
    def setUp(self):
        network = patch.object(tg.SESSION, 'get', side_effect=AssertionError('unexpected network'))
        network.start()
        self.addCleanup(network.stop)

    def lookup(self, html, kind='cover', slot=1):
        embed = f'<div class="tgme_widget_message">{html}</div>'.encode()
        with patch.object(tg, 'get', return_value=embed) as fetch:
            result = tg.public_url(POST, kind, slot)
            fetch.assert_called_once_with('https://t.me/example/123?embed=1&mode=tme', 3_000_000)
            return result

    def test_photo_slots_keep_gaps_and_generic_cover_uses_first_real_photo(self):
        html = f"""
          <a class="tgme_widget_message_photo_wrap" style="background-image:url('')"></a>
          <a class="tgme_widget_message_photo_wrap" style="background-image:url('{CDN}a.jpg')"></a>
          <a class="tgme_widget_message_photo_wrap" style="background-image:url({CDN}b.jpg)"></a>
        """
        with self.assertRaises(ValueError):
            self.lookup(html, 'image', 1)
        self.assertEqual(self.lookup(html, 'image', 2), CDN + 'a.jpg')
        self.assertEqual(self.lookup(html, 'image', 3), CDN + 'b.jpg')
        self.assertEqual(self.lookup(html), CDN + 'a.jpg')
        with self.assertRaises(ValueError):
            self.lookup(html, 'cover', 2)

    def test_player_slots_match_document_order_with_and_without_video_files(self):
        html = f"""
          <div class="tgme_widget_message_video_player">
            <i class="tgme_widget_message_video_thumb" style="background:url({CDN}a.jpg)"></i>
          </div>
          <div class="tgme_widget_message_roundvideo_player">
            <i class="tgme_widget_message_roundvideo_thumb" style="background:url({CDN}b.jpg)"></i>
            <video poster="{CDN}duplicate.jpg"></video>
          </div>
          <video poster="{CDN}c.jpg"></video>
          <i class="tgme_widget_message_video_thumb" style="background:url({CDN}d.jpg)"></i>
          <div class="tgme_widget_message_video_player"><video poster="{CDN}e.jpg"></video></div>
        """
        for slot, name in enumerate('abcde', 1):
            with self.subTest(slot=slot):
                self.assertEqual(self.lookup(html, 'cover', slot), CDN + name + '.jpg')
        with self.assertRaises(ValueError):
            self.lookup(html, 'cover', 6)

    def test_missing_video_cover_never_borrows_an_unrelated_photo_or_later_cover(self):
        html = f"""
          <a class="tgme_widget_message_photo_wrap" style="background:url({CDN}photo.jpg)"></a>
          <div class="tgme_widget_message_video_player"></div>
          <video poster="{CDN}next.jpg"></video>
        """
        with self.assertRaises(ValueError):
            self.lookup(html)
        self.assertEqual(self.lookup(html, 'cover', 2), CDN + 'next.jpg')
        self.assertEqual(self.lookup(html, 'image', 1), CDN + 'photo.jpg')

    def test_no_preview_for_text_or_untrusted_hosts(self):
        for html in ('<p>Text only</p>', '<video poster="https://telegram.org.example.com/a"></video>',
                     '<i class="tgme_widget_message_video_thumb" style="background:url(https://example.com/b)"></i>'):
            with self.subTest(html=html), self.assertRaises(ValueError):
                self.lookup(html)

    def test_private_and_invite_links_rejected_before_fetch(self):
        self.assertEqual(tg.post_parts('https://telegram.me/s/Example/123?single'), ('example', '123'))
        for path in ('c/12/34', 's/c/12/34', 'joinchat/12345', '+12345', 's/joinchat/12345'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                tg.archive('https://t.me/' + path, 'cover', 1)

    def test_missing_video_thumb_uses_only_telegram_open_graph_images(self):
        embed = b'<div class="tgme_widget_message"><video></video></div>'
        for url in (CDN + 'preview.jpg', 'https://example.org/other.jpg'):
            page = f'<meta property="og:image" content="{url}">'.encode()
            with patch.object(tg, 'get', side_effect=[embed, page]):
                if url.startswith(CDN):
                    self.assertEqual(tg.public_url(POST, 'cover', 1), url)
                else:
                    with self.assertRaises(ValueError):
                        tg.public_url(POST, 'cover', 1)

    def test_album_uses_one_embed_and_does_not_renumber_or_repeat_slots(self):
        photos = [CDN + 'first.jpg', '', CDN + 'third.jpg']
        with patch.object(tg, 'post_images', return_value=photos) as lookup, \
                patch.object(tg, 'get', return_value=b'bytes') as get, \
                patch.object(tg, 'write_jpeg') as write:
            tg.archive_slots(POST, 'image', '1,2,3,1')
            lookup.assert_called_once_with(POST, 'image')
            self.assertEqual([item.args[0] for item in get.call_args_list], [photos[0], photos[2]])
            self.assertEqual([item.args[1].name for item in write.call_args_list],
                             ['link-example-123-image-1.jpg', 'link-example-123-image-3.jpg'])
        for slots in ('0', '1,101', '1,-2', '1,', '1.5'):
            with self.subTest(slots=slots), self.assertRaises(ValueError):
                tg.archive_slots(POST, 'image', slots)


class PendingTests(unittest.TestCase):
    def test_only_missing_referenced_post_assets_are_retried(self):
        base = tg.RAW + 'media/tg/'
        image = base + 'link-example-123-image-2.jpg'
        cover = base + 'link-example-123-cover-1.jpg'
        video_cover = base + 'link-example-123-cover-3.jpg'
        existing = 'link-example-123-image-4.jpg'
        data = {'events': [{
            'media': [image, POST + '#flposter=' + quote(cover, safe=''), base + existing,
                      base + 'm5.mp4', 'https://example.org/link-example-123-cover-4.jpg'],
            'geoMedia': [base + 'link-example-123-1.mp4#flvposter=' + quote(video_cover, safe=''),
                         quote(image, safe=''), quote(base + 'link-example-123-image-5.jpg', safe='')],
        }]}
        with tempfile.TemporaryDirectory() as tmp, patch.object(tg, 'ROOT', Path(tmp)), \
                patch.object(tg, 'archive') as archive, patch.object(tg, 'video_cover') as generate:
            media = Path(tmp) / 'media/tg'
            media.mkdir(parents=True)
            (media / existing).touch()
            tg.pending(data, 20)
            generate.assert_not_called()
            post = 'https://t.me/example/123'
            self.assertCountEqual(archive.call_args_list, [
                call(post, 'image', 2), call(post, 'cover', 1), call(post, 'cover', 3), call(post, 'image', 5)
            ])


if __name__ == '__main__':
    unittest.main()
