import json
import tempfile
import unittest
from pathlib import Path

from vcshare import state, collect, notes


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.home = self.base / 'app'
        self.vault = self.base / 'vault'
        (self.vault / '.obsidian').mkdir(parents=True)

    def cfg(self):
        return state.save_config(self.home, str(self.vault), '视频摘录')

    def source(self):
        return {'platform': 'youtube', 'id': 'abcdefghijk', 'url': 'https://www.youtube.com/watch?v=abcdefghijk',
                'title': '示例任务', 'author': '示例作者', 'published': '2026-01-02',
                'subtitle_kind': 'uploaded', 'duration': 5,
                'segments': [{'start': 0, 'end': 2, 'text': '先确认要解决的问题。'},
                             {'start': 2, 'end': 5, 'text': '再用结果来验证。'}]}

    def draft(self):
        return {'title': '示例摘录', 'grade': 'B', 'grade_reason': '有参考价值，暂未安排近期应用',
                'summary': '先定义问题，再验证结果。',
                'takeaways': [{'point': '先定义问题', 'application': '目标不明确时', 'action': '写下一个验收条件'}],
                'chapters': [{'title': '定义与验证', 'first': 0, 'last': 1, 'paragraph_starts': [0, 1]}]}

    def test_config_is_separate_and_preserves_types(self):
        p = self.vault / '.obsidian/types.json'
        p.write_text(json.dumps({'types': {'其他': 'text', '状态': 'checkbox'}}))
        before = p.read_bytes()
        self.cfg()
        self.assertEqual(p.read_bytes(), before)
        self.assertTrue((self.home / 'config.json').exists())

    def test_conflicting_read_type_rejected_without_writing(self):
        p = self.vault / '.obsidian/types.json'
        p.write_text(json.dumps({'types': {'状态': 'text'}}))
        before = p.read_bytes()
        with self.assertRaises(ValueError): self.cfg()
        self.assertEqual(before, p.read_bytes())
        self.assertFalse((self.home / 'config.json').exists())

    def test_parent_prefix_and_symlink_escape_rejected(self):
        with self.assertRaises(ValueError): state.save_config(self.home, str(self.vault), '../other')
        outside = self.base / 'outside'; outside.mkdir()
        (self.vault / 'escape').symlink_to(outside, target_is_directory=True)
        with self.assertRaises(ValueError): state.save_config(self.home, str(self.vault), 'escape')

    def test_url_validation_and_youtube_variants(self):
        for url in ['https://www.youtube.com/watch?v=abcdefghijk', 'https://youtu.be/abcdefghijk', 'https://youtube.com/shorts/abcdefghijk']:
            self.assertEqual(collect.identify_url(url), ('youtube', 'abcdefghijk'))
        for url in ['http://127.0.0.1/a', 'https://youtube.com.evil.test/watch?v=abcdefghijk', 'file:///etc/passwd', 'https://u:p@youtube.com/watch?v=abcdefghijk']:
            with self.assertRaises(ValueError): collect.identify_url(url)

    def test_vtt_keeps_exact_times(self):
        text = 'WEBVTT\n\n00:00:01.100 --> 00:00:02.700\n第一句\n\n00:00:02.800 --> 00:00:05.000\n第二句\n'
        rows = collect.parse_vtt(text)
        self.assertEqual([r['text'] for r in rows], ['第一句', '第二句'])
        self.assertEqual(rows[0]['start'], 1.1)
        self.assertEqual(rows[-1]['end'], 5)

    def test_incomplete_or_out_of_order_draft_is_rejected(self):
        d = self.draft(); d['chapters'][0]['last'] = 0
        with self.assertRaises(ValueError): notes.validate_draft(self.source(), d)
        d = self.draft(); d['summary'] = ''
        with self.assertRaises(ValueError): notes.validate_draft(self.source(), d)

    def test_vtt_keeps_first_cue_after_leading_blank_display_line(self):
        text='WEBVTT\n\n00:00:08.540 --> 00:00:10.370 align:start\n \nHi<00:00:08.660><c> there.</c>\n\n'
        rows=collect.parse_vtt(text)
        self.assertEqual(rows,[{'start':8.54,'end':10.37,'text':'Hi there.'}])

    def test_rolling_captions_remove_display_carry_but_keep_spoken_repetition(self):
        text='WEBVTT\n\n00:00:00.000 --> 00:00:01.500\n \nHi<00:00:00.500><c> there.</c>\n\n00:00:01.500 --> 00:00:01.510\nHi there.\n \n\n00:00:01.510 --> 00:00:03.000\nHi there.\nI<00:00:02.000><c> agree agree.</c>\n\n'
        rows=collect.parse_vtt(text)
        self.assertEqual([r['text'] for r in rows],['Hi there.','I agree agree.'])
        self.assertEqual(rows[1]['start'],1.51)

    def test_plain_caption_repeated_sentence_is_not_deleted(self):
        text='WEBVTT\n\n1\n00:00:00.000 --> 00:00:01.000\nYes.\n\n2\n00:00:02.000 --> 00:00:03.000\nYes.\n'
        rows=collect.parse_vtt(text)
        self.assertEqual([r['text'] for r in rows],['Yes.','Yes.'])

    def test_publish_grade_unread_and_original_source(self):
        cfg = self.cfg(); result = notes.publish(cfg, self.source(), self.draft())
        p = Path(result['note'])
        self.assertEqual(p.parent.name, 'B级')
        self.assertIn('状态: false', p.read_text())
        self.assertIn('核心启示', p.read_text())
        full = Path(result['transcript']).read_text()
        self.assertIn('00:00–00:05', full)
        self.assertIn('先确认要解决的问题。', full)
        self.assertTrue(Path(result['source']).exists())

    def test_duplicate_preserves_read_and_user_notes(self):
        cfg = self.cfg(); result = notes.publish(cfg, self.source(), self.draft())
        p = Path(result['note'])
        p.write_text(p.read_text().replace('状态: false', '状态: true') + '\n我的手写备注\n')
        before = p.read_bytes()
        result2 = notes.publish(cfg, self.source(), self.draft())
        self.assertTrue(result2['duplicate'])
        self.assertEqual(before, p.read_bytes())
        self.assertTrue(notes.list_notes(cfg)[0]['read'])

    def test_never_adopts_existing_unmanaged_folder(self):
        (self.vault / '已有目录').mkdir()
        with self.assertRaises(ValueError): state.save_config(self.home, str(self.vault), '已有目录')


if __name__ == '__main__': unittest.main()
