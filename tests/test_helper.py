import base64, copy, importlib.util, io, json, pathlib, tempfile, unittest
import subprocess
import sys
from PIL import Image, ImageChops

SCRIPT = pathlib.Path(__file__).parents[1] / 'scripts/scanlation_helper.py'
sys.path.insert(0, str(SCRIPT.parent))
spec = importlib.util.spec_from_file_location('helper', SCRIPT)
h = importlib.util.module_from_spec(spec)
spec.loader.exec_module(h)

def region(x=1):
    return {'texts':['原文'], 'lines':[[[x,1],[x+3,1],[x+3,4],[x,4]]], 'translation':'中文', 'font_size':20}

class HelperTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = pathlib.Path(self.tmp.name)
        self.img = self.root/'001.png'; Image.new('RGB',(20,20)).save(self.img)
        self.path = self.root/'manga_translator_work/json/001_translations.json'
        buf=io.BytesIO(); Image.new('L',(20,20),255).save(buf,format='PNG')
        self.doc={'regions':[region(),region(10)],'mask_raw':base64.b64encode(buf.getvalue()).decode(), 'mask_is_refined':True,'paint_overlay':'untouched','stamp_overlay':'untouched','last_export_dir':'old'}
        h.atomic_json(self.path,self.doc)
    def tearDown(self): self.tmp.cleanup()
    def pack(self): return h.pack([str(self.img)])
    def apply(self,p,**kw): h.apply(p,**kw); return h.read_json(self.path)
    def test_prepare_never_reads_repo(self):
        cfg=h.prepare(self.root/'cfg', self.root/'does-not-exist', overrides={'ocr':{'ocr':'openai_ocr'},'translator':{'translator':'openai','api_key':'SECRET'},'render':{'renderer':'gemini'},'colorizer':{'colorizer':'openai'}})
        for c in cfg.values():
            self.assertEqual(c['translator']['translator'],'none'); self.assertFalse(c['cli']['export_from_local_json'])
            self.assertNotIn('SECRET',json.dumps(c)); self.assertEqual(c['ocr']['ocr'],'48px'); self.assertEqual(c['render']['renderer'],'default'); self.assertEqual(c['colorizer']['colorizer'],'none')
        self.assertIsNone(cfg['extract_raw']['upscale']['upscale_ratio'])
        self.assertIsNone(cfg['render_from_json']['upscale']['upscale_ratio'])
        self.assertEqual(cfg['upscale_only']['upscale']['upscaler'], 'mangajanai')
        self.assertEqual(cfg['upscale_only']['upscale']['upscale_ratio'], 2)
        fallback = h.safe_config({'upscale': {'upscaler': 'realcugan'}})
        self.assertEqual(fallback['upscale']['upscaler'], 'realcugan')
    def test_roundtrip_preserves_opaque_and_lines(self):
        p=self.pack(); self.assertNotIn('mask_raw',json.dumps(p)); self.assertNotIn('lines',p['pages'][0]['regions'][0])
        p['pages'][0]['regions'][0]['translation']='改\n译'
        d=self.apply(p)
        for k in ('mask_raw','mask_is_refined','paint_overlay','stamp_overlay','last_export_dir'): self.assertEqual(d[k],self.doc[k])
        self.assertEqual(d['regions'][0]['lines'],self.doc['regions'][0]['lines'])
        self.assertEqual(d['regions'][0]['translation_raw'],'改[BR]译'); self.assertFalse(d['skip_text_replacements']); self.assertFalse(d['skip_font_scaling'])
        self.assertTrue(pathlib.Path(str(self.path)+'.bak').exists())
    def test_old_list(self):
        h.atomic_json(self.path,[dict(region(),mask_raw=self.doc['mask_raw'])]); p=self.pack(); p['pages'][0]['regions'][0]['translation']='新'
        d=self.apply(p); self.assertIsInstance(d,list); self.assertEqual(d[0]['mask_raw'],self.doc['mask_raw'])
    def test_keep_original_local_mask_and_cache(self):
        cache=self.root/'manga_translator_work/inpainted/001_inpainted.png'; cache.parent.mkdir(); cache.write_bytes(b'cache')
        p=self.pack(); p['pages'][0]['regions'][0]['action']='keep_original'; d=self.apply(p)
        m=Image.open(io.BytesIO(base64.b64decode(d['mask_raw']))); self.assertEqual(m.getpixel((2,2)),0); self.assertEqual(m.getpixel((12,2)),255)
        self.assertEqual(len(d['regions']),1); self.assertFalse(cache.exists())
    def test_split_merge_and_add(self):
        p=self.pack(); p['pages'][0]['regions'][1]['merge_into']=0; d=self.apply(p); self.assertEqual(len(d['regions']),1); self.assertEqual(len(d['regions'][0]['lines']),2)
        p=self.pack(); p['pages'][0]['regions'][0]['split']=[dict(bbox=[1,1,4,4],translation='一'),dict(bbox=[10,1,13,4],translation='二')]
        p['pages'][0]['add_regions']=[dict(bbox=[5,8,9,12],translation='注',erase_background=False)]
        d=self.apply(p); self.assertEqual(len(d['regions']),3); self.assertEqual(d['mask_raw'],self.doc['mask_raw'])
        for r in d['regions']: self.assertTrue(r['texts']); self.assertTrue(h.valid_lines(r['lines']))
    def test_add_erase_changes_only_polygon(self):
        buf=io.BytesIO(); Image.new('L',(20,20)).save(buf,format='PNG'); self.doc['mask_raw']=base64.b64encode(buf.getvalue()).decode(); h.atomic_json(self.path,self.doc)
        p=self.pack(); p['pages'][0]['add_regions']=[dict(bbox=[6,6,9,9],translation='注',erase_background=True)]
        d=self.apply(p); m=Image.open(io.BytesIO(base64.b64decode(d['mask_raw']))); self.assertEqual(m.getpixel((7,7)),255); self.assertEqual(m.getpixel((1,1)),0)
    def test_refine_mask_replaces_only_the_selected_box_and_invalidates_cache(self):
        cache = self.root / 'manga_translator_work/inpainted/001_inpainted.png'
        cache.parent.mkdir()
        cache.write_bytes(b'stale')
        h.atomic_json(self.path, {str(self.img): self.doc})
        review = self.pack()
        review['pages'][0]['mask_refinements'] = [
            {'bbox': [0, 0, 7, 7], 'polygons': [[[1, 1], [4, 1], [1, 4]]]},
        ]
        doc = self.apply(review)[str(self.img)]
        before = Image.open(io.BytesIO(base64.b64decode(self.doc['mask_raw'])))
        after = Image.open(io.BytesIO(base64.b64decode(doc['mask_raw'])))
        self.assertEqual(ImageChops.difference(before, after).getbbox(), (0, 0, 7, 7))
        self.assertEqual(after.getpixel((2, 2)), 255)
        self.assertEqual(after.getpixel((4, 4)), 0)
        self.assertEqual(after.getpixel((10, 2)), 255)
        self.assertFalse(cache.exists())

    def test_apply_warns_only_for_connected_old_mask_outside_all_refinements(self):
        Image.new('RGB', (24, 24), 'white').save(self.img)
        mask = Image.new('L', (24, 24))
        for pixel in ((6, 5), (7, 6), (12, 4), (15, 4), (6, 14), (7, 14), (23, 23)):
            mask.putpixel(pixel, 255)
        data = io.BytesIO()
        mask.save(data, format='PNG')
        original = dict(region(), lines=[[[3, 3], [4, 3], [4, 4], [3, 4]]])
        h.atomic_json(self.path, {'regions': [original], 'mask_raw': base64.b64encode(data.getvalue()).decode()})
        pack = self.pack()
        boxes = ([2, 2, 7, 7], [10, 2, 15, 7], [2, 12, 7, 17], [7, 12, 12, 17], [20, 19, 24, 24])
        patches = []
        expected = Image.new('L', mask.size)
        for left, top, right, bottom in boxes:
            triangle = [[left, top], [left + 1, top], [left, top + 1]]
            patches.append({'bbox': [left, top, right, bottom], 'polygons': [triangle]})
            for point in triangle:
                expected.putpixel(tuple(point), 255)
        # The diagonal leak and the disconnected outside pixel both survive the write.
        expected.putpixel((7, 6), 255)
        expected.putpixel((15, 4), 255)
        pack['pages'][0]['mask_refinements'] = patches
        result = h.apply(pack)
        self.assertEqual(result['mask_refinement_warnings'], [
            'page 001 mask_refinements bbox [2, 2, 7, 7] leaves connected old mask outside the box. '
            'Check mask_raw and enlarge the bbox.'
        ])
        saved = h.read_json(self.path)
        self.assertEqual(h.validate(saved)['errors'], [])
        with Image.open(io.BytesIO(base64.b64decode(saved['mask_raw']))) as written:
            self.assertEqual(written.size, expected.size)
            self.assertEqual(written.tobytes(), expected.tobytes())

    def test_refinement_rejects_invalid_coordinates_and_protected_neighbors(self):
        triangle = [[[1, 1], [3, 1], [1, 3]]]
        for box, polygons, protect in [
            ([-1, 0, 7, 7], triangle, False),
            ([0, 0, 7, 7], [[[1, 1], [7, 1], [1, 4]]], False),
            ([0, 0, 7, 7], [[[1, 1], [2, 2], [3, 3]]], False),
            ([0, 0, 7, 7], triangle, True),
        ]:
            with self.subTest(box=box, polygons=polygons, protect=protect):
                review = self.pack()
                entry = review['pages'][0]
                entry['mask_refinements'] = [{'bbox': box, 'polygons': polygons}]
                if protect:
                    entry['regions'][0]['action'] = 'keep_original'
                with self.assertRaisesRegex(ValueError, 'mask_refinements'):
                    self.apply(review)
                self.assertEqual(h.read_json(self.path), self.doc)

    def test_refinement_cannot_partly_clear_a_neighboring_text_region(self):
        review = self.pack()
        review['pages'][0]['mask_refinements'] = [
            {'bbox': [0, 0, 12, 7], 'region_ids': [0],
             'polygons': [[[1, 1], [4, 1], [1, 4]]]},
        ]
        with self.assertRaisesRegex(ValueError, 'neighboring region'):
            self.apply(review)
        self.assertEqual(h.read_json(self.path), self.doc)

    def test_preserve_box_clears_detector_halo_and_rejects_active_text(self):
        p = self.pack()
        p['pages'][0]['mask_refinements'] = [{'bbox': [0, 0, 8, 8], 'polygons': []}]
        with self.assertRaisesRegex(ValueError, 'keep_original'):
            self.apply(p)
        p['pages'][0]['regions'][0]['action'] = 'keep_original'
        doc = self.apply(p)
        mask = Image.open(io.BytesIO(base64.b64decode(doc['mask_raw'])))
        self.assertEqual(mask.getpixel((6, 6)), 0)
        self.assertEqual(mask.getpixel((8, 6)), 255)
        self.assertEqual(mask.getpixel((10, 2)), 255)
    def test_new_small_text_uses_thin_outline_without_overriding_explicit_style(self):
        pack = self.pack()
        pack['pages'][0]['add_regions'] = [
            dict(bbox=[5,8,9,12], translation='呼……', font_size=25, erase_background=False),
            dict(bbox=[10,8,14,12], translation='注', erase_background=False,
                 fg_colors=[255,255,255], bg_colors=[0,0,0], stroke_width=0.09),
        ]
        default, custom = self.apply(pack)['regions'][-2:]
        self.assertEqual(default['fg_colors'], [0,0,0])
        self.assertEqual(default['bg_colors'], [255,255,255])
        self.assertEqual(default['stroke_width'], 0.035)
        self.assertEqual(custom['fg_colors'], [255,255,255])
        self.assertEqual(custom['bg_colors'], [0,0,0])
        self.assertEqual(custom['stroke_width'], 0.09)
    def test_stale_pack_blocked(self):
        p=self.pack(); self.doc['regions'][0]['translation']='other'; h.atomic_json(self.path,self.doc)
        with self.assertRaises(ValueError): self.apply(p)
    def test_qc_intercepts(self):
        for value in ('','a\nb',r'a\nb','a<br>b','【BR】a','[BR]a','a[BR][BR]b'):
            d=copy.deepcopy(self.doc); d['regions'][0]['translation']=value; self.assertTrue(h.validate(d)['errors'],value)
        d=copy.deepcopy(self.doc); d['regions'][0]['texts']=[]; self.assertTrue(h.validate(d)['errors'])
        d=copy.deepcopy(self.doc); d['regions'][0]['lines']=[[1,2]]; self.assertTrue(h.validate(d)['errors'])
        d=copy.deepcopy(self.doc); d['regions'][0]['translation_rich']={'schema':'richtext.v1','evil':True}; self.assertTrue(h.validate(d)['errors'])
        d=copy.deepcopy(self.doc); d['regions'][0]['translation']='かな'; self.assertTrue(h.validate(d)['warnings'])
    def test_qc_warns_for_commas_anywhere_and_periods_at_break_or_end(self):
        cases = (
            ('这一列。[BR]下一列', 1),
            ('这一列︒ [BR]下一列', 1),
            ('这一框。', 1),
            ('这一框︒  ', 1),
            ('第一列，[BR]第二列︒', 2),
            ('我已到了。明天见', 0),
            ('没 没有[BR]我……我也去', 0),
            ('会来吗？[BR]真好！[BR]嗯……[BR]我说——', 0),
        )
        comma_cases = [
            (template.format(mark), 1)
            for mark in '，︐、︑'
            for template in ('你说{}我听[BR]然后呢？', '想去补习{}[BR]他们也不让', '这一框{}')
        ]
        for translation, warning_count in [*cases, *comma_cases]:
            with self.subTest(translation=translation):
                doc = copy.deepcopy(self.doc)
                doc['regions'][0]['translation'] = translation
                report = h.validate(doc)
                self.assertEqual(report['errors'], [])
                self.assertEqual(len(report['warnings']), warning_count)
                for warning in report['warnings']:
                    self.assertTrue(warning.startswith('region 0: '), warning)

    def test_qc_allows_reviewed_noun_list_with_warning(self):
        translation = '带上纸、笔和墨水'
        pack = self.pack()
        pack['pages'][0]['regions'][0]['translation'] = translation
        self.apply(pack)
        qc = subprocess.run(
            [sys.executable, '-B', '-X', 'utf8', str(SCRIPT), 'qc-check', '--input', str(self.img)],
            capture_output=True, encoding='utf-8', check=True,
        )
        page, = json.loads(qc.stdout)['pages']
        self.assertEqual(page['errors'], [])
        self.assertEqual(len(page['warnings']), 1)
        self.assertTrue(page['warnings'][0].startswith('region 0: '))
        self.assertEqual(h.read_json(self.path)['regions'][0]['translation'], translation)

    def test_font_lock_only_explicit_change(self):
        p=self.pack(); p['pages'][0]['regions'][0]['font_size']=25; d=self.apply(p); self.assertTrue(d['skip_font_scaling'])
    def test_legacy_rich_change_drops_stale(self):
        rich={'format':'richtext.v1','blocks':[{'type':'paragraph','inlines':[{'type':'text','text':'旧','style':{}}]}]}
        h.atomic_json(self.path,[dict(region(),translation_rich=rich)])
        p=self.pack(); p['pages'][0]['regions'][0]['translation']='新'
        d=self.apply(p); self.assertNotIn('translation_rich',d[0])
    def test_legacy_keep_original_retains_mask(self):
        h.atomic_json(self.path,[dict(region(),mask_raw=self.doc['mask_raw']),region(10)])
        p=self.pack(); p['pages'][0]['regions'][0]['action']='keep_original'; d=self.apply(p)
        self.assertEqual(len(d),1)
        m=Image.open(io.BytesIO(base64.b64decode(d[0]['mask_raw']))); self.assertEqual(m.getpixel((2,2)),0); self.assertEqual(m.getpixel((12,2)),255)
    def test_split_discards_parent_rich(self):
        self.doc['regions'][0]['translation_rich']={'format':'richtext.v1','blocks':[{'type':'paragraph','inlines':[{'type':'text','text':'旧','style':{}}]}]}; h.atomic_json(self.path,self.doc)
        p=self.pack(); p['pages'][0]['regions'][0]['split']=[dict(bbox=[1,1,4,4],translation='新')]
        d=self.apply(p); self.assertNotIn('translation_rich',d['regions'][0])
    def test_qc_malformed_texts_reports_not_crashes(self):
        for value in (None,[1],{},'text'):
            d=copy.deepcopy(self.doc); d['regions'][0]['texts']=value
            self.assertTrue(h.validate(d)['errors'])
    def test_rich_rejects_nested_unknown_fields(self):
        rich={'format':'richtext.v1','blocks':[{'type':'paragraph','inlines':[{'type':'text','text':'字','style':{'stroke':{'arbitrary':True}}}]}]}
        self.assertFalse(h.rich_valid(rich))
    def test_split_and_annotation_explicit_font_lock(self):
        for operation in ('split','add'):
            h.atomic_json(self.path,self.doc); p=self.pack()
            item=dict(bbox=[1,6,4,9],translation='注',font_size=8)
            if operation=='split': p['pages'][0]['regions'][0]['split']=[item]
            else: p['pages'][0]['add_regions']=[dict(item,erase_background=False)]
            self.assertTrue(self.apply(p)['skip_font_scaling'])
    def test_repack_permits_repair_and_preserves_cache(self):
        cache=self.root/'manga_translator_work/inpainted/001_inpainted.png'; cache.parent.mkdir(); cache.write_bytes(b'cache')
        p=self.pack(); p['pages'][0]['regions'][0]['translation']='新'; self.apply(p)
        p=self.pack(); p['pages'][0]['regions'][0]['font_size']=24; d=self.apply(p)
        self.assertTrue(d['skip_font_scaling']); self.assertEqual(cache.read_bytes(),b'cache')
    def test_review_corrects_ocr_without_changing_lines(self):
        p=self.pack(); p['pages'][0]['regions'][0]['text']='校正原文'; d=self.apply(p)
        self.assertEqual(d['regions'][0]['texts'],['校正原文']); self.assertEqual(d['regions'][0]['lines'],self.doc['regions'][0]['lines'])
    def test_engine_image_keyed_dictionary(self):
        h.atomic_json(self.path,{str(self.img):self.doc}); p=self.pack(); p['pages'][0]['regions'][0]['translation']='新'
        d=self.apply(p); self.assertEqual(set(d),{str(self.img)}); self.assertEqual(d[str(self.img)]['mask_raw'],self.doc['mask_raw']); self.assertEqual(d[str(self.img)]['regions'][0]['translation'],'新')
        self.assertFalse(h.validate(d)['errors'])
    def test_apply_quarantines_original_map_to_prevent_reimport(self):
        source=self.root/'manga_translator_work/originals/001_original.json'; h.atomic_json(source,{'原文':'原文'})
        before=source.read_bytes(); p=self.pack(); p['pages'][0]['regions'][0]['translation']='新'; self.apply(p)
        self.assertFalse(source.exists()); self.assertEqual(pathlib.Path(str(source)+'.source.bak').read_bytes(),before)
    def test_engine_richtext_format(self):
        rich={'format':'richtext.v1','blocks':[{'type':'paragraph','inlines':[{'type':'text','text':'你','style':{}},{'type':'tcy','content':[{'type':'text','text':'!?','style':{}}]}]}]}
        self.assertTrue(h.rich_valid(rich))
        bad=copy.deepcopy(rich); bad['blocks'][0]['inlines'][0]['evil']=True; self.assertFalse(h.rich_valid(bad))
    def test_qc_rejects_guessed_legacy_rich_envelope(self):
        self.assertFalse(h.rich_valid({'schema':'richtext.v1','paragraphs':[{'runs':[{'text':'字'}]}]}))

    def test_ellipsis_lines_first_last_middle_and_multiple(self):
        texts=['学姐[BR]……','…[BR]唔','啊[BR] …… [BR]哈','…[BR]甲[BR]……']
        rows=[dict(region(),direction='h',translation=s) for s in texts]
        self.assertEqual(h.validate(dict(self.doc,regions=rows))['ellipsis_line_hints'],[
            dict(region_id=i, line_ids=ids, line_count=n) for i,(ids,n) in
            enumerate([([1],2),([0],2),([1],3),([0,2],3)])])

    def test_ellipsis_lines_unchanged_mixed_standalone_and_vertical(self):
        rows=[dict(region(),direction=d,translation=s) for d,s in [
            ('v','学姐[BR]……'),(None,'学姐[BR]……'),('h','……'),('h','还好[BR]是软的……'),
            ('h','高兴……[BR]还有一半……'),('h','哦[BR]……？'),('h','走[BR]啦！'),
            ('h','学姐[BR]︙︙'),('h','甲[BR]..'),('h','……[BR]　')]]
        self.assertNotIn('ellipsis_line_hints',h.validate(dict(self.doc,regions=rows)))

    def test_ellipsis_lines_invalid_breaks_are_still_errors(self):
        rows=[dict(region(),direction='h',translation=s) for s in
              ['[BR]……','字[BR][BR]……','字[BR]……[BR]',42]]
        report=h.validate(dict(self.doc,regions=rows))
        self.assertEqual(len(report['errors']),4)
        self.assertNotIn('ellipsis_line_hints',report)

    def test_ellipsis_lines_dry_output_ids_spacing_and_reflow(self):
        p=self.pack()
        a,b=p['pages'][0]['regions']
        a['action']='keep_original'
        b.update(direction='h',translation='下次[BR]……',line_spacing=4.0)
        q=self.root/'e.json'
        h.atomic_json(q,p)
        before=self.path.read_bytes()
        with tempfile.TemporaryDirectory() as out:
            page=h.mask_preview(None,q,pathlib.Path(out)/'dry.png')['pages'][0]
        self.assertEqual(before,self.path.read_bytes())
        self.assertEqual(page['ellipsis_line_hints'],[dict(region_id=0,line_ids=[1],line_count=2)])
        saved=self.apply(p)
        self.assertEqual(saved['regions'][0]['line_spacing'],4.0)
        self.assertEqual(saved['regions'][0]['translation_raw'],'下次[BR]……')
        self.assertFalse(saved['skip_font_scaling'])
        self.assertEqual(h.validate(saved)['ellipsis_line_hints'],page['ellipsis_line_hints'])

    def test_ellipsis_lines_dots_and_spacing_are_preserved(self):
        for dots in ('…','……','...','．．．','…… …'):
            r=dict(region(),direction='h',translation='甲[BR]'+dots,line_spacing=1.7)
            before=copy.deepcopy(r)
            report=h.validate(dict(self.doc,regions=[r]))
            self.assertEqual(report['ellipsis_line_hints'][0]['line_ids'],[1])
            self.assertEqual(report['warnings'],[])
            self.assertEqual(before,r)

    def test_vertical_review_dry_run_and_qc_use_output_ids_after_splits(self):
        self.doc['regions'][1].update(direction='v', alignment='center')
        h.atomic_json(self.path, self.doc)
        pack = self.pack()
        p = pack['pages'][0]
        p['regions'][0].update(action='keep_original')
        p['regions'][1].update(split=[
            dict(bbox=[4,4,7,8], translation='短句'), dict(bbox=[9,4,13,8], translation='等我[BR]一下…')])
        q = self.root/'edit.json'
        h.atomic_json(q, pack)
        before = self.path.read_bytes()
        with tempfile.TemporaryDirectory() as outside:
            preview = h.mask_preview(None, q, pathlib.Path(outside)/'dry.png')['pages'][0]
        self.assertEqual(before, self.path.read_bytes())
        want = [dict(region_id=1, alignment='center', columns=2)]
        self.assertEqual(preview.get('alignment_hints'), want)
        h.apply(pack)
        actual = h.read_json(self.path)
        self.assertEqual(h.validate(actual).get('alignment_hints'), want)
        self.assertEqual(actual['regions'][1]['alignment'], 'center')

    def test_vertical_review_only_explicit_vertical_multicolumn_text_needs_review(self):
        settings = [('v','center','你好[BR]朋友'),('v','right','你[BR]好[BR]吗'),
                    ('v',None,'来[BR]吧'),('v','left','甲[BR]乙'),('v','center','啊'),
                    ('v','center',' [BR]甲'),('v','center','甲[BR]　'),
                    ('h','center','甲[BR]乙'),('v','center','︙[BR]︙'),
                    ('v','center','！[BR]？'),(None,'center','甲[BR]乙')]
        rows = [dict(region(), direction=d, alignment=a, translation=t) for d,a,t in settings]
        doc = dict(regions=rows, mask_raw=self.doc['mask_raw'])
        qc = h.validate(doc)
        self.assertEqual(qc.get('alignment_hints'), [dict(region_id=0, alignment='center', columns=2),
            dict(region_id=1, alignment='right', columns=3),dict(region_id=2, alignment=None, columns=2)])
        self.assertFalse(qc['warnings'] or qc['errors'])
        self.assertNotIn('alignment_hints', h.validate(dict(doc, regions=rows[3:])))

    def test_vertical_review_count_visible_columns_despite_outer_padding(self):
        texts = ['甲[BR]　',' [BR]乙','甲[BR]乙[BR]　',' [BR]甲[BR]乙']
        rows = [dict(region(),direction='v',alignment='center',translation=t) for t in texts]
        report = h.validate(dict(self.doc,regions=rows))
        self.assertEqual(report.get('alignment_hints'),[
            dict(region_id=2, alignment='center', columns=2),
            dict(region_id=3, alignment='center', columns=2)])

    def test_vertical_review_style_only_keeps_original_dots_with_legacy_breaks(self):
        self.doc['regions'][0].update(direction='v',translation='等…\n我')
        h.atomic_json(self.path,self.doc)
        pack = self.pack()
        pack['pages'][0]['regions'][0]['alignment'] = 'left'
        row = self.apply(pack)['regions'][0]
        self.assertEqual((row['translation'],row['translation_raw']), ('等…[BR]我','等…[BR]我'))

    def test_vertical_review_invalid_columns_still_error_and_layout_does_not_mask_other_warnings(self):
        rows = [dict(region(), direction='v', alignment='center', translation=t)
                for t in ('[BR]错', '错[BR][BR]误', '好，[BR]吧', 42)]
        q = h.validate(dict(self.doc,regions=rows))
        self.assertEqual(len(q['errors']), 3)
        self.assertEqual(len(q['warnings']), 1)
        self.assertEqual(q.get('alignment_hints'), [dict(region_id=2, alignment='center', columns=2)])



class FastChapterTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        self.raw = self.root / 'raw'
        self.baseline = self.root / 'ocr.json'
        self.a = self.page(self.raw, '010')
        self.b = self.page(self.raw, '011')

    def page(self, folder, stem):
        folder.mkdir(parents=True, exist_ok=True)
        image = folder / (stem + '.png')
        Image.new('L', (20, 20)).save(image)
        h.atomic_json(h.project(image), {'regions': [dict(region(), font_size=54), region(10)],
                                         'mask_raw': base64.b64encode(image.read_bytes()).decode()})
        return image

    def cli(self, *args, code=0):
        result = subprocess.run([sys.executable, '-B', '-X', 'utf8', str(SCRIPT), *map(str, args)],
                                capture_output=True, encoding='utf8')
        self.assertEqual(result.returncode, code, result.stderr + result.stdout)
        return json.loads(result.stdout or result.stderr)

    def baseline_for(self, *paths):
        return self.cli('ocr-baseline', '--input', *(paths or [self.raw]), '--out', self.baseline)

    def scan(self, image, *options, code=0):
        return self.cli('qc-check', '--input', image, '--baseline', self.baseline, *options, code=code)

    def resize(self, image, size, index=0):
        p = h.project(image)
        doc = h.read_json(p)
        doc['regions'][index]['font_size'] = size
        h.atomic_json(p, doc)

    def apply_edits(self, pack, label, *options):
        edit = self.root / (label + '-edit.json')
        receipt = self.root / (label + '.json')
        h.atomic_json(edit, pack)
        result = self.cli('apply-review', '--review', edit, '--record-edits', *options)
        h.atomic_json(receipt, result)
        return receipt

    def test_baseline_cannot_be_replaced_with_smaller_writeback(self):
        self.baseline_for()
        original = self.baseline.read_bytes()
        self.resize(self.b, 38)
        self.cli('ocr-baseline', '--input', self.raw, '--out', self.baseline, code=2)
        self.assertEqual(self.baseline.read_bytes(), original)
        self.assertEqual(h.read_json(self.baseline)['pages'][1]['source_image_sha256'], h.digest(self.b))

    def test_repair_subdirectory_rejects_missing_selected_page_and_wrong_image(self):
        self.baseline_for()
        stage = self.page(self.root/'repair1/raw', '011')
        self.assertEqual(len(self.scan(stage)['pages']), 1)
        self.scan(stage.parent, '--only-pages', '010', '011', code=2)
        stage.write_bytes(b'another source')
        self.scan(stage, code=2)
        stage.write_bytes(self.b.read_bytes())
        h.project(stage).unlink()
        self.scan(stage, code=2)

    def test_duplicate_stem_and_missing_baseline_page(self):
        self.baseline_for(self.a)
        self.scan(self.b, code=2)
        second = self.page(self.root/'other', '010')
        self.cli('qc-check', '--input', self.a, second, '--baseline', self.baseline, code=2)
        self.cli('ocr-baseline', '--input', self.a, second, '--out', self.root/'duplicate.json', code=2)

    def test_post_scan_rejects_another_edit_at_the_same_path(self):
        self.baseline_for()
        edited = h.pack([self.a])
        edited['pages'][0]['regions'][0]['translation'] = '第一版'
        applied = self.apply_edits(edited, 'old')
        old_pre = self.root / 'old-pre.json'
        h.atomic_json(old_pre, self.scan(self.a, '--applied', applied))
        edited = h.pack([self.a])
        edited['pages'][0]['regions'][0]['translation'] = '最终版'
        self.apply_edits(edited, 'new')
        self.scan(self.a, '--pre-render', old_pre, code=2)

    def test_identical_lettering_from_abandoned_split_cannot_hide_warning(self):
        self.baseline_for()
        original = h.project(self.a).read_bytes()
        first = h.pack([self.a])
        first['pages'][0]['regions'][0]['split'] = [
            dict(bbox=[1, 1, 4, 4], translation='中文', font_size=12)]
        receipt = self.apply_edits(first, 'split')
        old = self.root / 'old.json'
        h.atomic_json(old, self.scan(self.a, '--applied', receipt))
        h.project(self.a).write_bytes(original)
        final = h.pack([self.a])
        final['pages'][0]['regions'][0]['font_size'] = 12
        receipt = self.apply_edits(final, 'accepted')
        self.scan(self.a, '--pre-render', old, code=2)
        self.assertIn('below 85%', self.scan(self.a, '--applied', receipt)['pages'][0]['warnings'][0])

    def test_old_receipt_with_identical_project_bytes_cannot_join_new_branch(self):
        self.baseline_for()
        original = h.project(self.a).read_bytes()
        first = h.pack([self.a])
        first['pages'][0]['regions'][0]['translation'] = '一'
        abandoned = self.apply_edits(first, 'abandoned')
        h.project(self.a).write_bytes(original)
        self.apply_edits(first, 'chosen')
        next_edit = h.pack([self.a])
        next_edit['pages'][0]['regions'][0]['translation'] = '二'
        last = self.apply_edits(next_edit, 'last')
        self.scan(self.a, '--applied', abandoned, last, code=2)

    def test_writeback_and_strict_threshold(self):
        self.baseline_for()
        self.resize(self.b, 17, 1)
        self.assertFalse(self.scan(self.b)['pages'][0]['warnings'])
        self.resize(self.b, 16.9, 1)
        self.assertIn('below 85%', self.scan(self.b, '--strict', code=1)['pages'][0]['warnings'][0])

    def test_baseline_qc_warns_only_for_unique_unreplaced_box_below_85_percent(self):
        image = self.b
        Image.new('L', (160, 160)).save(image)
        doc = {'regions': [region(x) for x in (5, 25, 45, 65, 65, 85, 105)],
               'mask_raw': base64.b64encode(image.read_bytes()).decode()}
        doc['regions'][1]['font_size'] = 17
        h.atomic_json(h.project(image), doc)
        self.baseline_for(image)
        edit = h.pack([image])
        page, = edit['pages']
        split, smaller, boundary, duplicate, twin, replaced, kept = page['regions']
        split['split'] = [
            dict(bbox=split['bbox'], translation='拆框', font_size=10),
            dict(bbox=[5, 6, 8, 9], translation='补字', font_size=8),
        ]
        smaller['font_size'] = 12
        boundary['font_size'] = 17  # exactly 85% of 20
        duplicate['font_size'] = twin['font_size'] = 12
        replaced['action'] = kept['action'] = 'keep_original'
        page['add_regions'] = [
            dict(bbox=replaced['bbox'], translation='新注', font_size=10, erase_background=False)
        ]
        receipt = self.apply_edits(edit, 'mixed')
        pre = self.scan(image, '--applied', receipt)
        pre_path = self.root / 'pre.json'
        h.atomic_json(pre_path, pre)
        self.resize(image, 11, index=2)
        post = self.scan(image, '--pre-render', pre_path)
        for size, report in ((12, pre), (11, post)):
            with self.subTest(stage=report['schema']):
                row, = report['pages']
                self.assertTrue(row['verified_history'])
                self.assertEqual(row['errors'], [])
                self.assertEqual(row['warnings'], [f'region 2: font_size {size} is below 85% of OCR font_size 17'])
                cells = row['font_sizes']
                self.assertNotIn(kept['bbox'], [cell['bbox'] for cell in cells])
                self.assertEqual([cell.get('reason') for cell in cells], [
                    'structural replacement', 'structural replacement', None, None,
                    'no unique exact OCR box', 'no unique exact OCR box', 'structural replacement',
                ])

    def test_011_pre_and_post_scans_across_two_rounds(self):
        self.baseline_for()
        prior = []
        image = self.b
        for label, before, after in [('first', 54, 38), ('repair', 38, 30)]:
            if prior:
                image = self.page(self.root/'repair1/raw', '011')
                h.project(image).write_bytes(h.project(self.b).read_bytes())
                marker = pathlib.Path('manga_translator_work/qc/011.json')
                (image.parent/marker).parent.mkdir()
                (image.parent/marker).write_bytes((self.raw/marker).read_bytes())
            edit = h.pack([image])
            edit['pages'][0]['regions'][1]['translation'] = label
            receipt = self.apply_edits(edit, label)
            pre = self.scan(image, '--applied', *prior, receipt)
            self.assertEqual(pre['pages'][0]['font_sizes'][0]['current'], before)
            pre_path = self.root / (label + '-before.json')
            h.atomic_json(pre_path, pre)
            self.resize(image, after)
            post = self.scan(image, '--pre-render', pre_path)
            row = post['pages'][0]['font_sizes'][0]
            self.assertEqual((row['ocr'], row['current']), (54, after))
            self.assertIn(f'font_size {after} is below 85%', post['pages'][0]['warnings'][0])
            post_path = self.root / (label + '-after.json')
            h.atomic_json(post_path, post)
            prior = [post_path]

    def test_only_applied_pages_can_exclude_replacements_across_rounds(self):
        self.baseline_for()
        edit = h.pack([self.raw])
        for page in edit['pages']:
            first, second = page['regions']
            first['split'] = [dict(bbox=first['bbox'], translation='新', font_size=12)]
            second['action'] = 'keep_original'
            page['add_regions'] = [dict(bbox=second['bbox'], translation='注', font_size=9, erase_background=False)]
        applied = self.apply_edits(edit, 'partial', '--only-pages', '010')
        self.resize(self.b, 12)
        rows = self.scan(self.raw, '--applied', applied)['pages']
        self.assertFalse(rows[0]['warnings'])
        self.assertTrue(all(r.get('reason') for r in rows[0]['font_sizes']))
        self.assertIn('below 85%', rows[1]['warnings'][0])
        next_edit = h.pack([self.a])
        next_edit['pages'][0]['regions'][0]['translation'] = '修'
        repair = self.apply_edits(next_edit, 'repair')
        report = self.scan(self.a, '--applied', applied, repair)['pages'][0]
        self.assertFalse(report['warnings'])
        self.assertTrue(all(r.get('reason') for r in report['font_sizes']))
        self.scan(self.a, '--applied', repair, code=2)

    def test_same_box_merge_is_incomparable_and_abandoned_receipt_rejected(self):
        doc = h.read_json(h.project(self.a))
        doc['regions'][1]['lines'] = [[[2, 2], [3, 2], [3, 3], [2, 3]]]
        h.atomic_json(h.project(self.a), doc)
        self.baseline_for()
        saved = h.project(self.a).read_bytes()
        edit = h.pack([self.a])
        edit['pages'][0]['regions'][1]['merge_into'] = 0
        edit['pages'][0]['regions'][0]['font_size'] = 12
        abandoned = self.apply_edits(edit, 'merge')
        row = self.scan(self.a, '--applied', abandoned)['pages'][0]
        self.assertFalse(row['warnings'])
        self.assertTrue(row['font_sizes'][0]['reason'])
        h.project(self.a).write_bytes(saved)
        self.scan(self.a, '--applied', abandoned, code=2)

    def apply_review_cli(self, review, *options, record=True, baseline=True, code=0):
        edit = self.root / 'repair-edit.json'
        h.atomic_json(edit, review)
        flags = ['--ocr-baseline', self.baseline] if baseline else []
        if record:
            flags.append('--record-edits')
        try:
            result = self.cli('apply-review', '--review', edit, *flags, *options, code=code)
        except json.JSONDecodeError as exc:
            self.fail(f'apply-review did not return a JSON result: {exc.doc}')
        if code == 2:
            self.assertTrue(result.get('error'), result)
        return result

    def writeback_post(self, image, sizes, *adopted, moved=()):
        pre = self.root / 'pre.json'
        post = self.root / 'post.json'
        h.atomic_json(pre, self.scan(image, '--applied', *adopted))
        project = h.project(image)
        doc = h.read_json(project)
        for row, size in zip(h.regions(doc), sizes, strict=True):
            row['font_size'] = size
        for index, x in moved:
            h.regions(doc)[index]['lines'] = region(x)['lines']
        h.atomic_json(project, doc)
        h.atomic_json(post, self.scan(image, '--pre-render', pre))
        return post

    def first_writeback(self, image, *options, sizes=(31, 12)):
        review = h.pack([image])
        review['pages'][0]['regions'][0]['translation'] = '初译'
        receipt = self.apply_edits(review, 'first', *options)
        return self.writeback_post(image, sizes, receipt)

    def assert_sizes(self, image, *sizes):
        self.assertEqual([r.get('font_size') for r in h.regions(h.read_json(h.project(image)))],
                         list(sizes))

    def assert_resets(self, result, *expected):
        if not expected:
            self.assertNotIn('ocr_font_size_resets', result)
            return
        self.assertCountEqual([(r['page'], r['region_id'], r['from'], r['to'])
                               for r in result['ocr_font_size_resets']], expected)

    def test_apply_baseline_resets_sizes_after_translation_and_mask_only_repairs(self):
        self.baseline_for(self.a)
        post = self.first_writeback(self.a)
        for label, sizes in [('translation', (31, 12)), ('mask', (24, 9))]:
            review = h.pack([self.a])
            page = review['pages'][0]
            if label == 'translation':
                page['regions'][0]['translation'] = '修订'
                del page['regions'][1]['font_size']
            else:
                page['erase_polygons'] = [region(8)['lines'][0]]
            result = self.apply_review_cli(review, '--applied', post)
            self.assert_resets(result, ('010', 0, sizes[0], 54), ('010', 1, sizes[1], 20))
            self.assert_sizes(self.a, 54, 20)
            doc = h.read_json(h.project(self.a))
            self.assertEqual(doc['regions'][0]['translation'], '修订')
            self.assertFalse(doc['skip_font_scaling'])
            if label == 'translation':
                receipt = self.root / 'repair.json'
                h.atomic_json(receipt, result)
                post = self.writeback_post(self.a, (24, 9), post, receipt)
            else:
                with Image.open(io.BytesIO(base64.b64decode(doc['mask_raw']))) as mask:
                    self.assertEqual(mask.getpixel((8, 2)), 255)

    def test_apply_baseline_page_lock_and_fit_dialogue(self):
        self.baseline_for(self.a)
        for mode, expected in [('keep', [31, 12]), ('existing', [31, 7]), ('split', [31, 7]),
                               ('add', [31, 12, 7]), ('locked-mask', [31, 12]), ('fit', [54, 7])]:
            with self.subTest(mode=mode):
                image = self.page(self.root / mode, '010')
                prior_flags = ['--keep-font-size'] if mode in ('locked-mask', 'fit') else []
                post = self.first_writeback(image, *prior_flags)
                review = h.pack([image])
                page = review['pages'][0]
                options = []
                note = dict(bbox=[10, 7, 13, 10], translation='注', font_size=7)
                if mode == 'keep':
                    options = ['--keep-font-size']
                elif mode in ('existing', 'fit'):
                    page['regions'][1]['font_size'] = 7
                    if mode == 'fit':
                        options = ['--fit-dialogue']
                elif mode == 'split':
                    page['regions'][1]['split'] = [note]
                elif mode == 'add':
                    page['add_regions'] = [dict(note, erase_background=False)]
                else:
                    page['erase_polygons'] = [region(8)['lines'][0]]
                result = self.apply_review_cli(review, '--applied', post, *options, record=False)
                self.assert_sizes(image, *expected)
                self.assertEqual(h.read_json(h.project(image))['skip_font_scaling'], mode != 'fit')
                self.assert_resets(result, *([('010', 0, 31, 54)] if mode == 'fit' else []))

    def test_apply_baseline_legacy_locks_and_mask_only_repair(self):
        for mode, locks, expected in [
            ('unlocked', (False, False), (54, 20)), ('locked', (True, True), (31, 12)),
            ('mixed', (False, True), (31, 12)), ('current', (False, False), (31, 7)),
            ('mask', (False, True), (31, 12)),
        ]:
            with self.subTest(mode=mode):
                image = self.page(self.root / mode, '010')
                doc = h.read_json(h.project(image))
                rows = doc['regions']
                rows[0]['mask_raw'] = doc['mask_raw']
                for row, locked in zip(rows, locks):
                    row['skip_font_scaling'] = locked
                h.atomic_json(h.project(image), rows)
                self.baseline = image.parent / 'ocr.json'
                self.baseline_for(image)
                post = self.first_writeback(image)
                review = h.pack([image])
                page = review['pages'][0]
                if mode == 'mask':
                    page['erase_polygons'] = [region(8)['lines'][0]]
                elif mode == 'current':
                    page['regions'][1]['font_size'] = 7
                else:
                    page['regions'][0]['translation'] = '返修'
                result = self.apply_review_cli(review, '--applied', post)
                self.assert_sizes(image, *expected)
                if mode == 'unlocked':
                    self.assert_resets(result, ('010', 0, 31, 54), ('010', 1, 12, 20))
                else:
                    self.assert_resets(result)
                if mode == 'mask':
                    self.assertTrue(h.read_json(h.project(image))[1]['skip_font_scaling'])

    def test_apply_baseline_restored_origin_ignores_abandoned_marker(self):
        image = self.page(self.root / 'origin', 'PageA')
        self.baseline_for(image)
        # A repair folder may spell the same chapter stem differently.
        image = self.page(self.root / 'rerun', 'pagea')
        original = h.project(image).read_bytes()
        review = h.pack([image])
        review['pages'][0]['regions'][0]['split'] = [dict(bbox=[1, 1, 4, 4], translation='弃')]
        self.apply_review_cli(review)
        h.project(image).write_bytes(original)
        fresh = h.pack([image])
        fresh['pages'][0]['regions'][1]['translation'] = '采用'
        result = self.apply_review_cli(fresh)
        row, = result['pages']
        self.assertIsNone(row['parent_apply_id'])
        marker = h.read_json(h.applied_marker(image))
        self.assertEqual(marker['excluded_boxes'], [])
        self.assertEqual((marker['apply_id'], marker['after_sha256']),
                         (row['apply_id'], h.digest(h.project(image))))
        self.assert_resets(result)

    def test_apply_baseline_excludes_current_and_historical_split_add_and_merged_union(self):
        doc = h.read_json(h.project(self.a))
        union = region(5)
        union['lines'][0][1:3] = [[10, 1], [10, 4]]
        doc['regions'] = [region(15), dict(region(), font_size=54), region(10),
                          union, region(5), region(7)]
        h.atomic_json(h.project(self.a), doc)
        self.baseline_for(self.a)
        post = self.first_writeback(self.a, sizes=(8, 31, 12, 11, 10, 9))
        review = h.pack([self.a])
        page = review['pages'][0]
        _, split, add, obsolete_union, target, source = page['regions']
        split['split'] = [dict(bbox=split['bbox'], translation='拆')]
        add['action'] = obsolete_union['action'] = 'keep_original'
        page['add_regions'] = [dict(bbox=add['bbox'], translation='加', erase_background=False)]
        source['merge_into'] = target['region_id']
        result = self.apply_review_cli(review, '--applied', post)
        self.assert_resets(result, ('010', 0, 8, 20))
        self.assert_sizes(self.a, 20, 31, 10, None)
        boxes = [split['bbox'], add['bbox'], obsolete_union['bbox']]
        marker = h.applied_marker(self.a)
        self.assertCountEqual(h.read_json(marker)['excluded_boxes'], boxes)

        # A later recorded edit adds another exclusion; the following repair uses the marker alone.
        review = h.pack([self.a])
        page = review['pages'][0]
        for row, size in zip(page['regions'], (7, 14, 13, 12), strict=True):
            row['font_size'] = size
        extra = [2, 8, 5, 11]
        page['add_regions'] = [dict(bbox=extra, translation='新', font_size=6, erase_background=False)]
        self.apply_edits(review, 'next')
        self.assertCountEqual(h.read_json(marker)['excluded_boxes'], [*boxes, extra])
        review = h.pack([self.a])
        review['pages'][0]['regions'][0]['translation'] = '再修'
        result = self.apply_review_cli(review)
        self.assert_resets(result, ('010', 0, 7, 20))
        self.assert_sizes(self.a, 20, 14, 13, 12, 6)

    def assert_rejected_unchanged(self, review, *options, **flags):
        def files():
            return {p: p.read_bytes() for p in self.raw.rglob('*') if p.is_file()}
        before = files()
        self.apply_review_cli(review, *options, code=2, **flags)
        self.assertEqual(files(), before)

    def test_apply_baseline_rejects_bad_second_page_before_writing_first(self):
        self.baseline_for()
        baseline = h.read_json(self.baseline)
        self.baseline = self.root / 'candidate-ocr.json'
        review = h.pack([self.raw])
        for page in review['pages']:
            page['regions'][0]['translation'] = '修订'
            page['erase_polygons'] = [region(8)['lines'][0]]
        # Include the first page's cache and original map in the byte-for-byte check.
        work = h.project(self.a).parent.parent
        cache = work / 'inpainted' / '010_inpainted.png'
        cache.parent.mkdir()
        cache.write_bytes(self.a.read_bytes())
        h.atomic_json(work / 'originals' / '010_original.json', {'原文': '旧'})

        for case in ('schema', 'missing-page', 'duplicate-page', 'image-hash', 'project-hash', 'bbox'):
            with self.subTest(case=case):
                data = copy.deepcopy(baseline)
                second = data['pages'][1]
                if case == 'schema':
                    data['schema'] = 'scanlation.review.v1'
                elif case == 'missing-page':
                    data['pages'].pop()
                elif case == 'duplicate-page':
                    second['page'] = '010'
                elif case == 'image-hash':
                    second['source_image_sha256'] = '0' * 64
                elif case == 'project-hash':
                    second['source_sha256'] = 'bad-hash'
                else:
                    second['regions'][0]['bbox'] = [1, 2]
                h.atomic_json(self.baseline, data)
                self.assert_rejected_unchanged(review)

        h.atomic_json(self.baseline, baseline)
        self.resize(self.b, 12)
        review['pages'][1] = h.pack([self.b])['pages'][0]
        for record in (False, True):
            with self.subTest(missing_marker=True, record=record):
                self.assert_rejected_unchanged(review, record=record)
        second_before = h.project(self.b).read_bytes()
        result = self.apply_review_cli(review, '--only-pages', '010')
        self.assertEqual([p['page'] for p in result['pages']], ['010'])
        self.assertEqual(h.project(self.b).read_bytes(), second_before)
        self.assertFalse(h.applied_marker(self.b).exists())

    def test_apply_baseline_rejects_mismatched_or_incomplete_marker(self):
        self.baseline_for(self.a)
        initial = h.pack([self.a])
        initial['pages'][0]['regions'][0]['translation'] = '已改'
        self.apply_review_cli(initial)
        review = h.pack([self.a])
        marker_path = h.applied_marker(self.a)
        marker = h.read_json(marker_path)
        for field, bad in [('apply_id', ''), ('after_sha256', '0' * 64),
                           ('source_image_sha256', '0' * 64), ('ocr_project_sha256', '0' * 64),
                           ('excluded_boxes', [[1, 2]])]:
            with self.subTest(field=field):
                h.atomic_json(marker_path, {**marker, field: bad})
                self.assert_rejected_unchanged(review)
        h.atomic_json(marker_path, {k: v for k, v in marker.items() if k != 'excluded_boxes'})
        self.assert_rejected_unchanged(review)

    def test_apply_baseline_validates_adopted_post_and_apply_chain_with_legacy_marker(self):
        doc = h.read_json(h.project(self.a))
        doc['regions'].append(region(6))
        h.atomic_json(h.project(self.a), doc)
        self.baseline_for(self.a)
        first = h.pack([self.a])
        first['pages'][0]['regions'][1]['split'] = [dict(bbox=[10, 1, 13, 4], translation='拆')]
        receipt = self.apply_edits(first, 'split')
        post = self.writeback_post(self.a, (31, 8, 9), receipt)
        second = h.pack([self.a])
        page = second['pages'][0]
        page['regions'][2]['action'] = 'keep_original'
        page['add_regions'] = [dict(bbox=[6, 1, 9, 4], translation='注', font_size=7,
                                    erase_background=False)]
        last = self.apply_edits(second, 'add', '--fit-dialogue')
        marker_path = h.applied_marker(self.a)
        marker = h.read_json(marker_path)
        legacy = {k: marker[k] for k in ('apply_id', 'after_sha256')}
        review = h.pack([self.a])
        options = ('--applied', post, last)
        marker_path.unlink()
        self.assert_rejected_unchanged(review, *options)
        h.atomic_json(marker_path, dict(legacy, apply_id=h.read_json(receipt)['pages'][0]['apply_id']))
        self.assert_rejected_unchanged(review, *options)
        h.atomic_json(marker_path, legacy)
        for history in [(post,), (last,), (last, post), (self.root / 'pre.json', last)]:
            with self.subTest(history=[p.name for p in history]):
                self.assert_rejected_unchanged(review, '--applied', *history)
        for path, key, value in [
            (post, 'verified_history', False), (post, 'errors', ['QC error']),
            (post, 'ocr_project_sha256', '0' * 64), (post, 'source_image_sha256', '0' * 64),
            (last, 'before_sha256', '0' * 64), (last, 'parent_apply_id', 'abandoned'),
            (last, 'after_sha256', '0' * 64),
        ]:
            with self.subTest(receipt=path.name, key=key):
                invalid = h.read_json(path)
                invalid['pages'][0][key] = value
                other = self.root / 'invalid.json'
                h.atomic_json(other, invalid)
                self.assert_rejected_unchanged(review, '--applied', *(other if p == path else p
                                                                      for p in (post, last)))
        result = self.apply_review_cli(review, *options)
        self.assert_resets(result, ('010', 0, 31, 54))
        self.assert_sizes(self.a, 54, 8, 7)
        self.assertCountEqual(h.read_json(marker_path)['excluded_boxes'], [[10, 1, 13, 4], [6, 1, 9, 4]])

    def test_apply_baseline_resets_only_unique_exact_boxes_with_positive_finite_ocr_size(self):
        doc = h.read_json(h.project(self.a))
        # The first pair shares an OCR box. Render moves one away and makes a different pair overlap.
        positions = [1, 1, 4, 7, 8, 9, 10, 11, 12, 13, 14]
        ocr_sizes = [20, 20, 20, 20, 0, -1, None, True, '20', 'out-of-range', 24.5]
        doc['regions'] = [dict(region(x), font_size=size) for x, size in zip(positions, ocr_sizes)]
        h.atomic_json(h.project(self.a), doc)
        self.baseline_for(self.a)
        first = self.apply_edits(h.pack([self.a]), 'first')
        sizes = (7,) * len(positions)
        post = self.writeback_post(self.a, sizes, first, moved=((1, 3), (3, 4)))

        # 1e400 is legal JSON and decodes to infinity. Keep the published baseline read-only.
        baseline_bytes = self.baseline.read_bytes()
        self.assertEqual(baseline_bytes.count(b'"out-of-range"'), 1)
        self.baseline = self.root / 'extreme-ocr.json'
        self.baseline.write_bytes(baseline_bytes.replace(b'"out-of-range"', b'1e400'))
        result = self.apply_review_cli(h.pack([self.a]), '--applied', post)
        self.assert_resets(result, ('010', 10, 7, 24.5))
        self.assert_sizes(self.a, *([7] * 10), 24.5)

    def test_apply_without_baseline_preserves_sizes_and_rejects_applied_option(self):
        self.baseline_for(self.a)
        post = self.first_writeback(self.a)
        review = h.pack([self.a])
        review['pages'][0]['regions'][0]['translation'] = '改译'
        self.assert_rejected_unchanged(review, '--applied', post, record=False, baseline=False)
        result = self.apply_review_cli(review, record=False, baseline=False)
        self.assert_sizes(self.a, 31, 12)
        self.assert_resets(result)

    def dotted_pre(self, *texts, direction='v', rich=False):
        path = h.project(self.a)
        data = h.read_json(path)
        data['regions'] = [dict(region(1+4*i), direction=direction) for i in range(len(texts))]
        h.atomic_json(path, data)
        self.baseline_for(self.a)
        pack = h.pack([self.a])
        for reg, text in zip(pack['pages'][0]['regions'], texts, strict=True):
            reg['translation'] = text
            if rich:
                reg['translation_rich'] = dict(format='richtext.v1', blocks=[
                    dict(type='paragraph', inlines=[dict(type='text', text=text)])])
        receipt = self.apply_edits(pack, 'first')
        pre = self.root/'pre.json'
        h.atomic_json(pre, self.scan(self.a, '--applied', receipt))
        return pre

    def dotted_post(self, pre, visible, raw, *, direction='v', rich=False, code=0, flags=()):
        path = h.project(self.a)
        doc = h.read_json(path)
        row = dict(region(1), translation=visible, direction=direction, translation_raw=raw)
        if rich:
            row['translation_rich'] = dict(format='richtext.v1', blocks=[
                dict(type='paragraph', inlines=[dict(type='text', text=visible)])])
        doc['regions'] = [row]
        h.atomic_json(path, doc)
        return self.scan(self.a, '--pre-render', pre, *flags, code=code)

    def test_vertical_review_strict_keeps_original_text_and_requires_both_fields(self):
        old = '…等等……[BR]哦——…'
        pre = self.dotted_pre(old)
        region0 = h.read_json(h.project(self.a))['regions'][0]
        self.assertEqual((region0['translation'], region0['translation_raw']), (old,old))
        row = h.read_json(pre)['pages'][0]['font_sizes'][0]
        self.assertEqual(row['translation'], old)
        self.assertEqual(row.get('vertical_ellipsis_expected'), '︙等等︙[BR]哦││︙')
        post = self.dotted_post(pre, '︙等等︙[BR]哦││︙', old, flags=('--strict',))
        self.assert_break_warnings(post)
        self.assertNotIn('vertical_ellipsis_expected', post['pages'][0]['font_sizes'][0])
        receipt = self.root/'post.json'
        h.atomic_json(receipt, post)
        fresh = h.pack([self.a])
        fresh['pages'][0]['regions'][0]['translation'] = '修订…'
        edit = self.apply_review_cli(fresh,'--applied',receipt)
        self.assertEqual(edit['pages'][0]['before_sha256'],post['pages'][0]['project_sha256'])

    def test_vertical_review_dot_count_text_and_boundary_corruption_are_fatal(self):
        old = '等…[BR]我'
        pre = self.dotted_pre(old)
        for text,raw in [('等……[BR]我',old), ('等…[BR]…[BR]我','等…[BR]…[BR]我'),
                         ('等︙︙[BR]我',old),('等[BR]我',old),('等︙[BR]她',old),
                         ('等[BR]︙我','等[BR]…我'), ('等︙我','等…我'),('等︙[BR]我',None),
                         ('等︙[BR]我','等……[BR]我'),('等︙[BR]我','等︙[BR]我'),
                         ('等︙[BR]我','等…[BR][BR]我'),('等︙[BR]我','等…我'),
                         ('等[BR]︙[BR]我',old),('等︙[BR]我','等…[BR]他')]:
            with self.subTest(text=text,raw=raw):
                res = self.dotted_post(pre,text,raw,code=2)
                self.assertIn('Render writeback',res['error'])

    def test_vertical_review_auto_fold_remains_a_strict_warning(self):
        pre = self.dotted_pre('…米露！')
        post = self.dotted_post(pre,'︙米[BR]露！','…米[BR]露！',code=1,flags=('--strict',))
        self.assert_break_warnings(post,0)
        self.dotted_post(pre,'︙米[BR]露！','…[BR]米露！',code=2)

    def test_vertical_review_inserted_break_cannot_split_a_dot_pair(self):
        pre = self.dotted_pre('…我……回去')
        self.dotted_post(pre,'︙我︙[BR]︙回去','…我…[BR]…回去',code=2)
        post = self.dotted_post(pre,'︙我︙[BR]回去','…我……[BR]回去')
        self.assert_break_warnings(post,0)

    def test_vertical_review_no_backward_guessing_or_direction_change(self):
        pre = self.dotted_pre('等…')
        self.dotted_post(pre,'等︙','等…',direction='h',code=2)
        self.dotted_post(pre,'等︙','等…',rich=True,code=2)
        report = h.read_json(pre)
        row = report['pages'][0]['font_sizes'][0]
        row['vertical_ellipsis_expected'] = '错︙'
        h.atomic_json(pre,report)
        self.dotted_post(pre,'错︙','等…',code=2)
        row.pop('vertical_ellipsis_expected')
        h.atomic_json(pre,report)
        self.dotted_post(pre,'等︙','等…',code=2)

    def test_vertical_review_horizontal_pre_cannot_authorize_conversion(self):
        pre = self.dotted_pre('啊…',direction='h')
        self.assertNotIn('vertical_ellipsis_expected',h.read_json(pre)['pages'][0]['font_sizes'][0])
        self.dotted_post(pre,'啊︙','啊…',code=2)

    def test_vertical_review_rich_and_ambiguous_runs_are_excluded(self):
        pre = self.dotted_pre('嗯…', rich=True)
        self.assertNotIn('vertical_ellipsis_expected',h.read_json(pre)['pages'][0]['font_sizes'][0])
        self.dotted_post(pre,'嗯︙','嗯…',code=2)

    def test_vertical_review_skip_consecutive_mixed_or_unverified_groups(self):
        pre = self.dotted_pre('甲…︙','乙………','丙……','丁︙…')
        rows = h.read_json(pre)['pages'][0]['font_sizes']
        self.assertTrue(all('vertical_ellipsis_expected' not in r for r in rows))
        path = h.project(self.a)
        doc = h.read_json(path)
        doc['regions'][0]['translation'] = '好…'
        h.atomic_json(path,doc)
        unknown = self.scan(self.a)['pages'][0]
        self.assertFalse(unknown['verified_history'])
        self.assertNotIn('vertical_ellipsis_expected',unknown['font_sizes'][0])

    def test_vertical_review_reordered_rotated_boxes_match_one_to_one(self):
        pre = self.dotted_pre('哦…','啊…')
        path = h.project(self.a)
        doc = h.read_json(path)
        doc['regions'] = [dict(region(11),direction='v',translation='啊︙',translation_raw='啊…'),
                          dict(region(16),direction='v',translation='哦︙',translation_raw='哦…')]
        h.atomic_json(path,doc)
        self.assert_break_warnings(self.scan(self.a,'--pre-render',pre))
        doc['regions'][0].update(translation='哦︙',translation_raw='哦…')
        h.atomic_json(path,doc)
        self.scan(self.a,'--pre-render',pre,code=2)

    def test_vertical_review_refit_still_checks_verified_single_dot_replacement(self):
        pre = dict(bbox=[1,2,20,70], translation='好…', current=27, vertical_ellipsis_expected='好︙')
        after = dict(bbox=[1,2,20,70], translation='好︙', region_id=6,
                     reason='structural replacement', current=25)
        want = [dict(region_id=6,before=27,after=25)]
        self.assertEqual(h.refit_hints([pre],[after]),want)
        self.assertEqual(h.refit_hints([pre],[dict(after,translation='好…')]),want)
        self.assertFalse(h.refit_hints([pre],[dict(after,translation='好[BR]︙')]))
        self.assertFalse(h.refit_hints([pre,dict(pre,translation='别人')],[after]))
        self.assertFalse(h.refit_hints([pre],[after,dict(after,translation='另一个')]))

    def test_vertical_review_alignment_hints_survive_cli_strict_and_added_columns(self):
        self.baseline_for(self.a)
        pack = h.pack([self.a])
        rows = pack['pages'][0]['regions']
        rows[0].update(direction='v', alignment='center', translation='甲[BR]乙')
        rows[1].update(direction='v', alignment='center', translation='…米露！')
        receipt = self.apply_edits(pack,'first')
        pre = self.scan(self.a,'--applied',receipt,'--strict')
        want = [dict(region_id=0, alignment='center', columns=2)]
        self.assertEqual(pre['pages'][0].get('alignment_hints'),want)
        self.assertEqual(self.cli('qc-check','--input',self.a,'--strict')['pages'][0]['alignment_hints'],want)
        checkpoint = self.root/'pre.json'
        h.atomic_json(checkpoint,pre)
        doc = h.read_json(h.project(self.a))
        doc['regions'][1].update(translation='︙米[BR]露！',translation_raw='…米[BR]露！')
        h.atomic_json(h.project(self.a),doc)
        post = self.scan(self.a,'--pre-render',checkpoint,'--strict',code=1)
        self.assert_break_warnings(post,1)
        self.assertEqual(post['pages'][0]['alignment_hints'],want+[dict(region_id=1,alignment='center',columns=2)])
        self.assertTrue(post['pages'][0]['verified_history'])


    def test_ellipsis_lines_cli_strict_and_added_fold(self):
        self.baseline_for(self.a)
        p=h.pack([self.a])
        a,b=p['pages'][0]['regions']
        a.update(direction='h',translation='学姐[BR]……')
        b.update(direction='h',translation='下次……')
        receipt=self.apply_edits(p,'first')
        pre=self.scan(self.a,'--applied',receipt,'--strict')
        want=[dict(region_id=0,line_ids=[1],line_count=2)]
        self.assertEqual(pre['pages'][0]['ellipsis_line_hints'],want)
        self.assertEqual(self.cli('qc-check','--input',self.a,'--strict')['pages'][0]['ellipsis_line_hints'],want)
        checkpoint=self.root/'pre.json'
        h.atomic_json(checkpoint,pre)
        doc=h.read_json(h.project(self.a))
        doc['regions'][1].update(translation='下次[BR]……',translation_raw='下次[BR]……')
        h.atomic_json(h.project(self.a),doc)
        post=self.scan(self.a,'--pre-render',checkpoint,'--strict',code=1)
        self.assert_break_warnings(post,1)
        self.assertEqual(post['pages'][0]['ellipsis_line_hints'],want+[dict(region_id=1,line_ids=[1],line_count=2)])

    def prepare_writeback(self, *translations):
        path = h.project(self.a)
        doc = h.read_json(path)
        doc['regions'] = [region(1 + 4 * i) for i in range(len(translations))]
        h.atomic_json(path, doc)
        self.baseline_for(self.a)
        review = h.pack([self.a])
        for row, text in zip(review['pages'][0]['regions'], translations, strict=True):
            row['translation'] = text
        receipt = self.apply_edits(review, 'reviewed')
        pre = self.root / 'pre.json'
        h.atomic_json(pre, self.scan(self.a, '--applied', receipt))
        return pre

    def scan_writeback(self, pre, rows, *flags, code=0):
        path = h.project(self.a)
        doc = h.read_json(path)
        doc['regions'] = []
        for x, text, raw in rows:
            row = dict(region(x), translation=text)
            if raw is not None:
                row['translation_raw'] = raw
            doc['regions'].append(row)
        h.atomic_json(path, doc)
        return self.scan(self.a, '--pre-render', pre, *flags, code=code)

    def assert_break_warnings(self, report, *region_ids):
        page, = report['pages']
        self.assertEqual(page['errors'], [])
        self.assertCountEqual(page['warnings'], [
            f'region {i}: engine inserted [BR] during render; inspect column breaks' for i in region_ids])

    def test_writeback_warns_on_real_auto_breaks_after_region_reordering(self):
        pre = self.prepare_writeback('是名人耶！', '谢谢老师！', '好的')
        report = self.scan_writeback(pre, [(5, '谢谢[BR]老师！', '谢谢[BR]老师！'),
                                           (9, '好的', None),
                                           (1, '是名[BR]人耶！', '是名[BR]人耶！')])
        self.assert_break_warnings(report, 0, 2)

    def test_writeback_vertical_ellipsis_strict_report_seeds_next_repair(self):
        pre = self.prepare_writeback('要保密哦……')
        rows = [(1, '要保[BR]密哦︙', '要保[BR]密哦︙')]
        report = self.scan_writeback(pre, rows)
        self.assert_break_warnings(report, 0)
        strict = self.scan(self.a, '--pre-render', pre, '--strict', code=1)
        self.assertEqual(strict, report)
        post = self.root / 'post.json'
        h.atomic_json(post, strict)
        review = h.pack([self.a])
        review['pages'][0]['regions'][0]['translation'] = '这是秘密'
        receipt = self.apply_review_cli(review, '--applied', post)
        self.assertEqual(receipt['pages'][0]['before_sha256'], report['pages'][0]['project_sha256'])
        self.assertEqual(h.regions(h.read_json(h.project(self.a)))[0]['translation'], '这是秘密')

    def test_writeback_preserves_existing_breaks_across_vertical_punctuation(self):
        old = '甲……——，。、[BR]乙丙'
        pre = self.prepare_writeback(old)
        text = '甲︙││︐︒︑[BR]乙丙'
        for visible, raw, folded in [(text, old, False), (text + '[BR]丁', old, None),
                                     (text, text, None), (text, text + '[BR]错', None),
                                     (text, '甲︙││︐︒︑[BR]乙[BR]丙', True),
                                     ('甲︙││︐︒︑[BR]乙[BR]丙', old, True)]:
            with self.subTest(visible=visible, raw=raw):
                report = self.scan_writeback(pre, [(1, visible, raw)], code=2 if folded is None else 0)
                if folded is not None:
                    page = report['pages'][0]
                    self.assertFalse(page['errors'])
                    warnings = [w for w in page['warnings'] if 'engine inserted [BR]' in w]
                    self.assertEqual(len(warnings), int(folded))

    def test_writeback_rejects_changed_text_deleted_and_moved_breaks_even_with_raw(self):
        old = '第一[BR]版'
        pre = self.prepare_writeback(old)
        for visible in ['错译', '第一版', '第[BR]一版', '第[BR]一版[BR]本', None, 7]:
            for raw in [old, '第[BR]一[BR]版', visible]:
                with self.subTest(visible=visible, raw=raw):
                    result = self.scan_writeback(pre, [(1, visible, raw)], code=2)
                    self.assertIn('pre-render translations', result['error'])

    def test_writeback_rejects_illegal_breaks_in_visible_text_or_raw_evidence(self):
        old = '甲……乙丙'
        pre = self.prepare_writeback(old)
        for broken in ['[BR]甲︙乙丙', '甲︙乙丙[BR]', '甲︙[BR][BR]乙丙',
                       '甲︙[BR] [BR]乙丙', '甲︙\n乙丙', '甲︙<br>乙丙', '甲︙【BR】乙丙']:
            for visible, raw in [(broken, old), ('甲︙乙丙', broken)]:
                with self.subTest(visible=visible, raw=raw):
                    result = self.scan_writeback(pre, [(1, visible, raw)], code=2)
                    self.assertIn('pre-render translations', result['error'])

    def test_writeback_binds_unique_boxes_before_exact_text_matches(self):
        pre = self.prepare_writeback('AB', 'A[BR]B')
        self.assert_break_warnings(self.scan_writeback(pre, [(5, 'A[BR]B', None), (1, 'AB', None)]))
        self.assert_break_warnings(self.scan_writeback(pre, [(5, 'A[BR]B', None), (1, 'A[BR]B', None)]), 1)
        result = self.scan_writeback(pre, [(5, 'AB', 'AB'), (1, 'A[BR]B', 'A[BR]B')], code=2)
        self.assertIn('pre-render translations', result['error'])

    def test_writeback_finds_complete_matching_in_both_orders(self):
        pre = self.prepare_writeback('ABC', 'A[BR]BC', '对')
        rows = [(12, 'A[BR]B[BR]C', None), (12, '对', None), (12, 'AB[BR]C', None)]
        for ordered in [rows, rows[::-1]]:
            with self.subTest(order=ordered):
                self.assert_break_warnings(self.scan_writeback(pre, ordered), 0, 2)
        for invalid in [rows[:2], rows + [rows[0]], [rows[2], rows[1], rows[2]]]:
            with self.subTest(invalid=invalid):
                self.assertIn('Render writeback', self.scan_writeback(pre, invalid, code=2)['error'])

    def test_writeback_prefers_most_exact_matches_among_complete_assignments(self):
        pre = self.prepare_writeback('ABC', 'A[BR]BC')
        rows = [(12, 'A[BR]BC', None), (12, 'A[BR]B[BR]C', None)]
        for ordered, folded in [(rows, 1), (rows[::-1], 0)]:
            with self.subTest(order=ordered):
                self.assert_break_warnings(self.scan_writeback(pre, ordered), folded)

class MaskPreviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        self.input = self.root / 'input'
        self.input.mkdir()
        self.image = self.input / '001.png'
        self.source = Image.new('RGB', (220, 250), 'white')
        self.source.save(self.image)
        self.mask = Image.new('L', self.source.size)
        self.mask.putpixel((61, 77), 255)
        self.side = h.project(self.image)
        self.out = self.root / 'result' / 'proof.png'
        self.edits = self.root / 'edit.json'
        self.save()

    def body(self):
        buffer = io.BytesIO()
        self.mask.save(buffer, format='PNG')
        return {'regions': [region()], 'mask_raw': 'data:image/png;base64,' +
                base64.b64encode(buffer.getvalue()).decode()}

    def save(self, doc=None):
        h.atomic_json(self.side, self.body() if doc is None else doc)

    def pack(self):
        review = h.pack([self.image])
        h.atomic_json(self.edits, review)
        return review

    def cli(self, *args, error=False, parser=False):
        proc = subprocess.run([sys.executable, '-B', '-X', 'utf8', str(SCRIPT), 'mask-preview', *map(str, args)],
                              capture_output=True, encoding='utf-8')
        self.assertEqual(proc.returncode, 2 if error or parser else 0, proc.stderr)
        if parser:
            self.assertIn('usage:', proc.stderr)
        elif error:
            self.assertFalse(proc.stdout)
            return json.loads(proc.stderr)['error']
        else:
            return json.loads(proc.stdout)['pages']

    def render(self, *args, review=False, **flags):
        source = ('--review', self.edits) if review else ('--input', self.image)
        return self.cli(*source, '--out', self.out, *args, **flags)

    def tree(self):
        return {p.relative_to(self.input): (p.read_bytes(), p.stat().st_mtime_ns)
                for p in self.input.rglob('*') if p.is_file()}

    def test_input_rgb_overlay_full_page_and_single_directory_name(self):
        (row,) = self.cli('--input', self.input, '--out', self.out.parent, '--grid', 0)
        target = self.out.parent / '001-mask-preview.png'
        self.assertEqual(row['out'], str(target))
        self.assertEqual((row['leaked_mask_boxes'], row['mask_refinement_warnings']), ([], []))
        with Image.open(target) as view:
            self.assertEqual((view.mode, view.size), ('RGB', self.source.size))
            self.assertEqual(view.getpixel((60, 77)), (255, 255, 255))
            red, green, blue = view.getpixel((61, 77))
            self.assertGreater(red, green)
            self.assertTrue(0 < green <= blue < 255)

    def test_crop_uses_absolute_ticks_and_preserves_native_pixels(self):
        args = ('--bbox', 37, 63, 155, 171)
        self.render(*args, '--grid', 0)
        with Image.open(self.out) as im:
            plain = im.copy()
        self.assertEqual(plain.size, (118, 108))
        self.assertNotEqual(plain.getpixel((24, 14)), (255, 255, 255))
        self.render(*args)
        with Image.open(self.out) as grid:
            self.assertNotEqual(grid.getpixel((50 - 37, 27)), plain.getpixel((13, 27)))
            self.assertNotEqual(grid.getpixel((90, 100 - 63)), plain.getpixel((90, 37)))
            self.assertEqual(grid.getpixel((50, 50)), plain.getpixel((50, 50)))
            first_label = grid.crop((15, 0, 58, 15))
        self.render('--bbox', 87, 113, 205, 221)
        with Image.open(self.out) as shifted:
            # Identical tick positions, different absolute numerals.
            self.assertTrue(ImageChops.difference(first_label, shifted.crop((15, 0, 58, 15))).getbbox())

    def test_dry_run_all_mask_operations_matches_commit_without_writing(self):
        from PIL import ImageDraw
        for i in range(6):
            ImageDraw.Draw(self.source).ellipse((75, 51 + 12*i, 80, 56 + 12*i), fill='black')
        self.source.save(self.image)
        self.mask.paste(255, (103, 46, 145, 171))
        self.mask.paste(255, (1, 1, 5, 5))
        doc = self.body()
        doc['regions'].append({'lines': [[[103,46],[144,46],[144,170],[103,170]]],
                               'texts':['魔王様'], 'translation':'魔王大人︙', 'direction':'v', 'font_size':42})
        self.save(doc)
        work = self.side.parent.parent
        for rel in ['json/001_translations.json.bak', 'inpainted/001_inpainted.png',
                    'originals/001_original.json', 'ellipsis/001.png/previous/proof.json', 'qc/001.json']:
            dest = work / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b'old evidence')
        review = self.pack()
        page = review['pages'][0]
        page['regions'][0]['action'] = 'keep_original'
        page['regions'][1]['clean_trailing_ellipsis'] = True
        page['add_regions'] = [dict(bbox=[20,180,28,188], translation='注', erase_background=True)]
        page['erase_polygons'] = [[[30,180],[51,180],[51,189],[30,189]]]
        page['mask_refinements'] = [dict(bbox=[40,175,55,196], polygons=[[[45,181],[49,181],[45,187]]])]
        h.atomic_json(self.edits, review)
        before = self.tree()
        (row,) = self.render('--grid', 0, review=True)
        self.assertEqual(self.tree(), before)
        with Image.open(self.out) as preview:
            dry = preview.copy()
        result = h.apply(review)
        self.assertEqual(result['ellipsis_cleanup'][0]['status'], 'cleaned')
        self.assertEqual(row['mask_refinement_warnings'], result.get('mask_refinement_warnings', []))
        self.render('--grid', 0)
        # Re-open both views separately so only the cyan patch boundary can differ.
        with Image.open(self.out) as applied:
            committed = applied.copy()
        no_frame = dry.copy()
        draw = ImageDraw.Draw(no_frame)
        for x in range(40, 55):
            for y in (175, 195):
                draw.point((x,y), fill=committed.getpixel((x,y)))
        for y in range(175, 196):
            for x in (40,54):
                draw.point((x,y), fill=committed.getpixel((x,y)))
        self.assertIsNone(ImageChops.difference(no_frame, committed).getbbox())
        for point in ((22,182),(34,183),(46,182),(78,53)):
            self.assertGreater(dry.getpixel(point)[0], dry.getpixel(point)[1])
        for point in ((2,2),(42,183)):
            self.assertEqual(dry.getpixel(point), self.source.getpixel(point))

    def test_exact_shared_diagonal_leak_excludes_disconnected_and_new_ink(self):
        base = [(5,5),(6,6),(7,7),(8,8),(9,9),(10,9),(7,10),(9,6),(6,3),(7,3)]
        for xy in base:
            self.mask.putpixel(xy, 19)
        self.save()
        review = self.pack()
        page = review['pages'][0]
        a, b, c = [3,4,6,6], [10,9,12,12], [6,2,8,4]
        page['mask_refinements'] = [
            dict(bbox=a, polygons=[[[3,4],[5,4],[5,5]]]),
            dict(bbox=b, polygons=[[[10,9],[11,9],[11,10]]]),
            dict(bbox=c, polygons=[[[6,2],[7,2],[6,3]]])]
        page['erase_polygons'] = [[[7,8],[8,8],[8,10],[7,10]]]
        h.atomic_json(self.edits, review)
        (row,) = self.render('--grid', 0, review=True)
        self.assertEqual(row['leaked_mask_boxes'], [
            dict(bbox=a, leaked_bbox=[6,6,10,10], suggested_enlarged_bbox=[3,4,10,10]),
            dict(bbox=b, leaked_bbox=[6,6,10,10], suggested_enlarged_bbox=[6,6,12,12])])
        self.assertEqual(row['mask_refinement_warnings'], h.apply(review)['mask_refinement_warnings'])
        with Image.open(self.out) as view:
            green = view.getpixel((6,6))
            self.assertGreater(green[1], 240)
            self.assertLess(green[0], 100)
            for xy in [(7,7),(8,8),(9,9)]:
                self.assertEqual(view.getpixel(xy), green)
            for xy in [(7,10),(9,6),(7,3),(7,8),(10,9)]:
                self.assertNotEqual(view.getpixel(xy), green)

    def test_adjacent_patches_are_removed_from_outside_before_seeding(self):
        self.mask.paste(255, (19,20,23,22))
        self.save()
        review = self.pack()
        patches = [dict(bbox=[x,18,x+3,24], polygons=[[[x,18],[x+1,18],[x,20]]]) for x in (18,21)]
        review['pages'][0]['mask_refinements'] = patches
        h.atomic_json(self.edits, review)
        row = self.render(review=True)[0]
        self.assertEqual((row['leaked_mask_boxes'], row['mask_refinement_warnings']), ([], []))

    def test_one_box_unions_separate_leaks_at_image_edge_and_keeps_full_coordinates(self):
        for point in [(0,0),(1,1),(2,2),(1,8),(2,9),(3,10)]:
            self.mask.putpixel(point, 50)
        self.save()
        review = self.pack()
        review['pages'][0]['mask_refinements'] = [dict(bbox=[0,0,2,9], polygons=[[[0,0],[1,0],[0,2]]])]
        h.atomic_json(self.edits, review)
        row = self.render('--bbox', 50, 60, 100, 120, review=True)[0]
        self.assertEqual(row['leaked_mask_boxes'], [dict(bbox=[0,0,2,9], leaked_bbox=[2,2,4,11],
                                                       suggested_enlarged_bbox=[0,0,4,11])])

    def test_component_scan_matches_independent_pixel_oracle_after_operations(self):
        from collections import deque
        from random import Random
        rng = Random(285)
        width, height = 22, 18
        boxes = [[0,0,4,5], [4,1,8,6], [10,8,12,9], [19,14,22,18]]
        patches = [(b, Image.new('L', (b[2]-b[0], b[3]-b[1]), 0)) for b in boxes]
        def inside(x, y, box):
            return box[0] <= x < box[2] and box[1] <= y < box[3]
        def bounds(points):
            xs, ys = zip(*points)
            return [min(xs), min(ys), max(xs) + 1, max(ys) + 1]
        for density in (0.07, 0.31, 0.76, 1):
            original = {(x,y) for y in range(height) for x in range(width) if rng.random() < density}
            raw = Image.new('L', (width,height))
            for point in original:
                raw.putpixel(point, rng.randint(1,255))
            stream = io.BytesIO()
            raw.save(stream, format='PNG')
            doc = {'mask_raw':base64.b64encode(stream.getvalue()).decode()}
            # Clear an old bridge and paint new pixels beside it before replacing patches.
            operations = [([[[8,1],[8,1],[8,16],[8,16]]],0), ([[[2,9],[7,9],[7,9],[2,9]]],255)]
            diagnostics = {}
            warnings = h.mask_edit(doc,operations,patches,raw.size,diagnostics=diagnostics)
            outside = {p for p in original if not (p[0]==8 and 1<=p[1]<=16)
                       and not any(inside(*p,b) for b in boxes)}
            expected = []
            all_pixels = set()
            for box in boxes:
                old_inside = {p for p in original if inside(*p,box)}
                pending = deque((x+dx,y+dy) for x,y in old_inside for dx in (-1,0,1) for dy in (-1,0,1)
                                if (x+dx,y+dy) in outside)
                reached = set()
                while pending:
                    point = pending.popleft()
                    if point in reached:
                        continue
                    reached.add(point)
                    x,y = point
                    pending.extend((x+dx,y+dy) for dx in (-1,0,1) for dy in (-1,0,1)
                                   if (x+dx,y+dy) in outside and (x+dx,y+dy) not in reached)
                if reached:
                    expected.append(dict(bbox=box, leaked_bbox=bounds(reached), suggested_enlarged_bbox=
                                    bounds(reached | {(box[0],box[1]),(box[2]-1,box[3]-1)})))
                    all_pixels.update(reached)
            self.assertEqual(diagnostics.get('leaked_mask_boxes', []), expected)
            self.assertEqual(len(warnings), len(expected))
            highlight = diagnostics.get('highlight', Image.new('L', raw.size))
            self.assertEqual({(x,y) for y in range(height) for x in range(width)
                              if highlight.getpixel((x,y))}, all_pixels)

    def test_all_containers_with_and_without_mask_edits(self):
        body = self.body()
        for doc in (body, {str(self.image): body, 'metadata': 3},
                    [dict(region(), mask_raw=body['mask_raw']), dict(region(10), mask_raw=body['mask_raw'])]):
            with self.subTest(container=type(doc)):
                self.save(doc)
                self.render('--grid', 0)
                review = self.pack()
                review['pages'][0]['erase_polygons'] = [[[30,30],[34,30],[34,34],[30,34]]]
                h.atomic_json(self.edits, review)
                before = self.tree()
                self.render('--grid', 0, review=True)
                self.assertEqual(self.tree(), before)
                with Image.open(self.out) as view:
                    self.assertGreater(view.getpixel((32,32))[0], view.getpixel((32,32))[1])

    def test_absent_ambiguous_masks_and_legacy_loss_of_metadata(self):
        raw = self.body()['mask_raw']
        for doc in (dict(regions=[]), [region()], [dict(region(), mask_raw=raw), dict(region(20), mask_raw='other')]):
            self.save(doc)
            self.pack()
            for review in (False, True):
                self.assertIn('mask', self.render(review=review, error=True))
                self.assertFalse(self.out.exists())
        self.save([dict(region(), mask_raw=raw)])
        review = self.pack()
        review['pages'][0]['regions'][0]['action'] = 'keep_original'
        h.atomic_json(self.edits, review)
        self.assertIn('without an output region', self.render(review=True, error=True))

    def test_complete_project_hash_project_path_and_image_dimensions(self):
        self.save({str(self.image): self.body(), 'stamp':'before'})
        review = self.pack()
        self.side.write_bytes(self.side.read_bytes() + b' ')
        self.assertIn('stale', self.render(review=True, error=True))
        review['pages'][0]['project'] = str(self.root / 'other-project.json')
        h.atomic_json(self.edits, review)
        self.assertIn('path', self.render(review=True, error=True))
        Image.new('RGB', (120,150)).save(self.image)
        self.assertIn('size', self.render(error=True))
        self.assertFalse(self.out.exists())

    def test_strict_selection_both_modes_and_multi_page_output(self):
        second = self.input / 'Two.png'
        second.write_bytes(self.image.read_bytes())
        h.atomic_json(h.project(second), self.body())
        h.atomic_json(self.edits, h.pack([self.input]))
        for source in [('--input', self.input), ('--review', self.edits)]:
            self.cli(*source, '--only-pages', '001', 'missing', '--out', self.out, error=True)
            self.cli(*source, '--only-pages', 'two', 'Two', '--out', self.out, error=True)
            self.cli(*source, '--bbox', 0, 0, 5, 5, '--out', self.out.parent, error=True)
            self.cli(*source, '--out', self.out, error=True)
            self.cli(*source, '--out', self.root / 'file.jpg', error=True)
            self.assertEqual(self.cli(*source, '--only-pages', 'two', '--out', self.out)[0]['page'], 'Two')
            self.assertEqual([r['page'] for r in self.cli(*source, '--out', self.out.parent)], ['001','Two'])

    def test_duplicate_page_stems_both_modes_and_missing_unselected_root_protection(self):
        second = self.root / 'other' / self.image.name
        second.parent.mkdir()
        second.write_bytes(self.image.read_bytes())
        h.atomic_json(h.project(second), self.body())
        h.atomic_json(self.edits, h.pack([self.image,second]))
        for src in [('--input',self.image,second), ('--review',self.edits)]:
            self.assertIn('Duplicate', self.cli(*src,'--out',self.out.parent,error=True))
        empty_root = self.root / 'empty'
        empty_root.mkdir()
        self.cli('--input', self.image, empty_root, '--only-pages','001','--out',empty_root/'sub'/'p.png',error=True)
        self.assertFalse((empty_root/'sub').exists())

    def test_all_output_paths_checked_before_writing_including_aliases(self):
        import os
        self.pack()
        for dest in (self.image, self.input/'p.png', self.input/'deep'/'sub'/'p.png'):
            for source in [('--input',self.input), ('--review',self.edits)]:
                before = self.tree()
                self.cli(*source, '--out', dest, error=True)
                self.assertEqual(self.tree(), before)
        alias = self.root / 'alias'
        if os.name == 'nt':
            subprocess.run(['cmd','/c','mklink','/J',str(alias),str(self.input)], capture_output=True, check=True)
        else:
            alias.symlink_to(self.input, target_is_directory=True)
        self.cli('--input', self.image, '--out', alias/'nested'/'fail.png', error=True)
        self.assertFalse((self.input/'nested').exists())
        self.out.parent.mkdir()
        second = self.input/'002.png'
        second.write_bytes(self.image.read_bytes())
        h.atomic_json(h.project(second), self.body())
        (self.out.parent/'002-mask-preview.png').hardlink_to(second)
        self.cli('--input', self.input, '--out', self.out.parent, error=True)
        self.assertFalse((self.out.parent/'001-mask-preview.png').exists())

    def test_invalid_bbox_grid_exclusivity_and_no_selected_pages(self):
        for box in ((-1,0,1,1),(0,0,221,2),(0,0,2,251),(5,0,5,1),(0,2,1,1)):
            self.render('--bbox', *box, error=True)
        self.render('--grid', -1, error=True)
        self.render('--grid', '2.5', parser=True)
        self.render('--bbox', 0, 0, 2, parser=True)
        self.cli('--out', self.out, parser=True)
        self.cli('--input',self.image,'--review',self.edits,'--out',self.out,parser=True)
        self.cli('--input',self.root/'empty','--out',self.out,error=True)
        self.assertFalse(self.out.parent.exists())


class InpaintPreviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        self.raw = self.root / 'input'
        self.raw.mkdir()
        self.out = self.root / 'out'
        self.box = (60, 60, 124, 124)

    @staticmethod
    def row(box, **style):
        l, t, r, b = box
        return dict(region(), lines=[[[l,t],[r,t],[r,b],[l,b]]], **style)

    @staticmethod
    def encoded(mask):
        data = io.BytesIO()
        mask.save(data, format='PNG')
        return base64.b64encode(data.getvalue()).decode()

    def make(self, stem='001', rows=None, raw=None, clean=None, mask=None):
        image = self.raw / (stem + '.png')
        raw = raw or Image.new('RGB', (240,240), 'white')
        raw.save(image)
        folder = h.project(image).parent.parent / 'inpainted'
        folder.mkdir(parents=True, exist_ok=True)
        clean_path = folder / (stem + '_inpainted.png')
        (clean or Image.new('RGB', raw.size, 'white')).save(clean_path)
        body = dict(regions=rows if rows is not None else [self.row(self.box)],
                    mask_raw=self.encoded(mask or Image.new('L', raw.size)))
        h.atomic_json(h.project(image), body)
        return image, clean_path, body

    def preview(self, **kwargs):
        self.out = self.root / (self.out.name + 'x')
        return h.inpaint_preview([self.raw], self.out, **kwargs)

    def items(self, **kwargs):
        return self.preview(**kwargs)['pages'][0]['items']

    def cli(self, *args, code=0):
        proc = subprocess.run([sys.executable, '-B', '-X', 'utf8', str(SCRIPT), 'inpaint-preview', *map(str,args)],
                              capture_output=True, encoding='utf8')
        self.assertEqual(proc.returncode, code, proc.stderr)
        self.assertFalse(proc.stdout if code else proc.stderr)
        return json.loads(proc.stderr if code else proc.stdout)

    def test_white_balloon_type_outline_and_one_sided_line(self):
        raw = Image.new('RGB', (240,240), 'white')
        raw.paste('black', (76,65,84,103))
        mask = Image.new('L', raw.size)
        mask.paste(255, (76,65,84,103))
        for stroke, sides, selected in [(0,0,False),(.1,0,False),(.1,1,False),(0,2,False),(.05,2,True),(0,3,True)]:
            for band in [(60,38,124,54),(60,130,124,146),(38,60,54,124)][:sides]:
                raw.paste('black', band)
            self.make(rows=[self.row(self.box, stroke_width=stroke)], raw=raw, mask=mask)
            with self.subTest(stroke=stroke, sides=sides):
                self.assertEqual(bool(self.items()), selected)

    def test_zero_and_absent_stroke_on_artwork(self):
        for color in ((225,225,225), (25,25,25), (255,238,255), (90,90,90)):
            for style in ({}, {'stroke_width': 0}):
                clean = Image.new('RGB', (240,240), 'white')
                clean.paste(color, self.box)
                raw = clean.copy()
                raw.paste('white', (69,69,115,115))
                raw.paste('black', (73,73,110,110))
                self.make(raw=raw, clean=clean, rows=[self.row(self.box, **style)])
                self.assertIn('clean_nonwhite', self.items()[0]['reasons'])

    def test_near_white_sparse_line_and_detail_lost_inside_mask(self):
        box = (48,48,208,208)
        for value, length, found in [(252,0,True),(254,0,False),(255,19,False),(255,20,True)]:
            clean = Image.new('RGB', (256,256), (value,)*3)
            clean.paste('black',(56,48,57,48+length))
            raw = clean.copy()
            raw.paste('black',(90,60,104,195))
            mask = Image.new('L', raw.size)
            mask.paste(255,box)
            self.make(rows=[self.row(box)], raw=raw, clean=clean, mask=mask)
            self.assertEqual(bool(self.items()), found, (value,length))

    def test_exclude_neighbors_and_mask_count_valid_samples_at_edges(self):
        neighbor = (75,40,85,145)
        raw = Image.new('RGB', (240,240), 'white')
        raw.paste('black',neighbor)
        clean = raw.copy()
        raw.paste('black',(60,38,124,54))
        mask = Image.new('L',raw.size)
        mask.paste(1,(60,38,124,54))
        self.make(rows=[self.row(self.box),self.row(neighbor),self.row((0,0,3,3))], raw=raw, clean=clean, mask=mask)
        items = self.items()
        self.assertEqual([i['region_id'] for i in items], [1,2])
        self.assertIn('insufficient_clean',items[1]['reasons'])
        self.assertIn('insufficient_sides',items[1]['reasons'])
        raw = Image.new('RGB',(240,240),'white')
        raw.paste('black',(70,70,80,100))
        self.make(raw=raw)
        self.assertEqual(self.items()[0]['reasons'],['raw_nonwhite'])
        # Exactly the inner 6 and the outer 22+ pixels are outside the sampled bands.
        for band, found in [((60,54,124,60),False),((60,22,124,38),False),((60,38,124,54),True)]:
            raw = Image.new('RGB', raw.size, 'white')
            raw.paste('black',band)
            raw.paste('black',(38,60,54,124))
            self.make(rows=[self.row(self.box,stroke_width=.05)],raw=raw)
            self.assertEqual(bool(self.items()), found)

    def test_containers_missing_broken_ambiguous_or_wrong_size_mask(self):
        image, _, body = self.make()
        row = body['regions'][0]
        legacy = [dict(row, mask_raw=body['mask_raw'])]
        for doc in (body,{str(image):body},legacy):
            h.atomic_json(h.project(image),doc)
            self.assertFalse(self.items())
        for doc in ([row],{'regions':[row]},{str(image):{'regions':[row]}}):
            h.atomic_json(h.project(image),doc)
            self.assertEqual(self.items()[0]['reasons'], ['mask_unavailable'])
        wrong = self.encoded(Image.new('L',(10,10)))
        for doc in (dict(body,mask_raw='bogus!'),dict(body,mask_raw=wrong),legacy+[dict(row,mask_raw=wrong)]):
            h.atomic_json(h.project(image),doc)
            with self.assertRaisesRegex(ValueError,'001'):
                self.items()

    def apply_round(self, pack, baseline, label, only):
        edit, applied, post = (self.root / (label+s+'.json') for s in ('-edit','-apply','-post'))
        h.atomic_json(edit,pack)
        receipt = h.apply(pack, only_pages=only, record_edits=True)
        h.atomic_json(applied, dict(receipt, review_sha256=h.digest(edit)))
        pre = self.root / 'pre.json'
        h.atomic_json(pre,h.baseline_qc([self.raw],only,baseline,[applied],None))
        for stem in only:
            path = h.project(self.raw/(stem+'.png'))
            body = h.read_json(path)
            body['render_writeback'] = True
            h.atomic_json(path,body)
        h.atomic_json(post,h.baseline_qc([self.raw],only,baseline,[],pre))
        return edit, applied, post

    def test_partial_apply_current_round_and_post_writeback_evidence(self):
        image, _, original = self.make()
        self.make('002')
        baseline = self.root/'baseline.json'
        h.create_ocr_baseline([self.raw],None,baseline)
        pack = h.pack([self.raw])
        stale = self.apply_round(pack,baseline,'old',['001'])
        h.atomic_json(h.project(image),original)
        current = self.apply_round(pack,baseline,'current',['001'])
        pages = self.preview(edits=[stale,current])['pages']
        self.assertEqual([p['edit_evidence']['mode'] for p in pages], ['verified','pixels_only'])
        self.assertNotEqual(h.read_json(current[1])['pages'][0]['after_sha256'],pages[0]['project_sha256'])
        for groups in ([stale], [current,current]):
            with self.assertRaisesRegex(ValueError,'001'):
                self.preview(edits=groups)
        for idx, field, value in [(2,'errors',['bad']), (2,'verified_history',False), (2,'project_sha256','bad'),
                                  (2,'apply_id','bad'), (1,'source_image_sha256','bad'), (1,'before_sha256','bad')]:
            original_bytes = current[idx].read_bytes()
            data = h.read_json(current[idx])
            data['pages'][0][field] = value
            h.atomic_json(current[idx],data)
            with self.assertRaises(ValueError):
                self.preview(edits=[current])
            current[idx].write_bytes(original_bytes)
        current[0].write_bytes(current[0].read_bytes()+b' ')
        with self.assertRaises(ValueError):
            self.preview(edits=[current])

    def test_geometry_after_split_protection_unboxed_erase_and_multi_box_remainder(self):
        image, clean, _ = self.make(rows=[self.row((5,5,20,20)),self.row((35,80,215,105))])
        baseline = self.root/'baseline.json'
        h.create_ocr_baseline([image],None,baseline)
        pack = h.pack([image])
        page = pack['pages'][0]
        page['regions'][0]['action'] = 'keep_original'
        page['regions'][1]['split'] = [dict(bbox=b,text='字',translation='字') for b in ((35,80,55,105),(195,80,215,105))]
        page['mask_refinements'] = [dict(bbox=[4,4,22,22],polygons=[]),
                                   dict(bbox=[21,75,53,100],polygons=[[[35,80],[50,80],[50,92]]])]
        page['erase_polygons'] = [[[42,84],[200,84],[200,88],[42,88]], [[1,201],[3,201],[3,204],[1,204]]]
        triple = self.apply_round(pack,baseline,'split',['001'])
        Image.new('RGB',(240,240),'white').save(clean)
        page = self.preview(edits=[triple])['pages'][0]
        self.assertEqual((page['selected_region_count'],page['edit_only_count']),(2,3))
        first, second, *loose = page['items']
        self.assertEqual([first['region_id'],second['region_id']], [0,1])
        self.assertEqual(first['crop_bbox'],[0,27,103,153])
        self.assertEqual([i['bbox'] for i in loose], [[4,4,22,22],[1,201,4,205],[103,84,147,89]])
        self.assertTrue(all(i['region_id'] is None for i in loose))

    def check_pixels(self, report, paths_by_page):
        for page in report['pages']:
            for item in page['items']:
                l,t,r,b = item['crop_bbox']
                coverage = Image.new('1',(r-l,b-t))
                total = 0
                for tile in item['tiles']:
                    x,y,right,bottom = tile['src_bbox']
                    w, height = right-x, bottom-y
                    self.assertTrue(l <= x < right <= r and t <= y < bottom <= b)
                    coverage.paste(1,(x-l,y-t,right-l,bottom-t))
                    total += w*height
                    meta = report['sheets'][tile['sheet']-1]
                    with Image.open(meta['path']) as sheet:
                        self.assertEqual(sheet.size,(meta['width'],meta['height']))
                        self.assertLessEqual(sheet.width,1536)
                        self.assertLessEqual(sheet.height,2400)
                        top = tile['row_y'] + 36
                        self.assertIsNotNone(ImageChops.invert(sheet.crop((0,top-36,sheet.width,top))).getbbox())
                        for i, path in enumerate(paths_by_page[page['page']]):
                            left = i*(w+4)
                            got = sheet.crop((left,top,left+w,top+height))
                            with Image.open(path) as src:
                                self.assertEqual(got.tobytes(),src.convert('RGB').crop(tile['src_bbox']).tobytes())
                self.assertEqual(coverage.getextrema(),(1,1))
                self.assertEqual(total,(r-l)*(b-t))

    def test_two_and_three_columns_identical_pixels_padding_and_titles(self):
        import numpy as np
        pixels = np.random.default_rng(17).integers(0,256,(200,230,3),dtype=np.uint8)
        image, clean, _ = self.make(rows=[self.row((2.8,60.1,52.2,198.5))],
                                    raw=Image.fromarray(pixels),clean=Image.fromarray(255-pixels))
        png = self.root/'chosen'/image.name
        png.parent.mkdir()
        Image.fromarray(pixels[:,:,::-1]).save(png)
        for rendered in ([],[png]):
            report = self.preview(rendered=rendered)
            self.assertEqual(report['columns'], ['RAW','INPAINTED']+(['RENDERED'] if rendered else []))
            item = report['pages'][0]['items'][0]
            self.assertEqual(item['bbox'],[2,60,53,199])
            self.assertEqual(item['crop_bbox'],[0,12,101,200])
            self.check_pixels(report,{'001':[image,clean,*rendered]})

    def test_sheet_packing_natural_order_oversize_and_empty_manifest(self):
        self.make('2')
        small = self.make('10',clean=Image.new('RGB',(240,240),'red'))
        dims = (825,2440)
        large = self.make('11',rows=[self.row((0,0,*dims))],raw=Image.new('RGB',dims,'green'),
                          clean=Image.new('RGB',dims,'blue'))
        last = self.make('12',clean=Image.new('RGB',(240,240),'red'))
        report = self.preview()
        self.assertEqual(set(report),{'schema','columns','pages','sheets'})
        pages = report['pages']
        self.assertEqual([p['page'] for p in pages],['2','10','11','12'])
        self.assertEqual(len(pages[2]['items'][0]['tiles']),4)
        self.assertEqual(pages[2]['items'][0]['tiles'][-1]['sheet'],pages[3]['items'][0]['tiles'][0]['sheet'])
        self.check_pixels(report,{'10':small[:2],'11':large[:2],'12':last[:2]})
        empty = self.preview(only_pages=['2'])
        self.assertEqual((empty['pages'][0]['items'],empty['sheets'],list(self.out.iterdir())),([],[],[]))

    def test_page_selection_and_duplicate_stems_before_filtering(self):
        self.make('Ab')
        self.make('C')
        self.assertEqual(self.preview(only_pages=['ab'],include_all=True)['pages'][0]['selected_region_count'],1)
        for opts in ({'only_pages':['ab','AB']},{'only_pages':['absent']},{'only_pages':[]},{'include_all':True}):
            with self.assertRaises(ValueError):
                self.preview(**opts)
        other = self.raw/'nested'
        other.mkdir()
        (other/'aB.bmp').write_bytes((self.raw/'Ab.png').read_bytes())
        with self.assertRaisesRegex(ValueError,'Duplicate'):
            self.preview(only_pages=['C'])

    def test_unique_matching_clean_and_mixed_nested_rendered_pngs(self):
        a, clean, _ = self.make('a')
        b, _, _ = self.make('b')
        rendered = self.root/'render'
        nested = rendered/'input'
        nested.mkdir(parents=True)
        rb = self.root/'other-round'/'b.png'
        rb.parent.mkdir()
        ra = nested/'a.png'
        ra.write_bytes(a.read_bytes())
        rb.write_bytes(b.read_bytes())
        self.preview(only_pages=['a'],rendered=[ra])
        self.preview(rendered=[rendered,rb])
        for paths in ([rendered], [rendered,ra,rb]):
            with self.assertRaisesRegex(ValueError,'[ab]'):
                self.preview(rendered=paths)
        for bad in ('wrong-size','broken','not-png'):
            if bad == 'broken':
                rb.write_bytes(b'bad')
            else:
                Image.new('RGB',(3,3) if bad == 'wrong-size' else (240,240)).save(rb,'BMP' if bad=='not-png' else 'PNG')
            with self.assertRaisesRegex(ValueError,'b'):
                self.preview(rendered=[ra,rb])
        duplicate = clean.with_suffix('.bmp')
        duplicate.write_bytes(clean.read_bytes())
        with self.assertRaisesRegex(ValueError,'a.*inpainted'):
            self.preview()
        duplicate.unlink()
        Image.new('L',(2,2)).save(clean)
        with self.assertRaisesRegex(ValueError,'a'):
            self.preview()
        clean.unlink()
        with self.assertRaisesRegex(ValueError,'a.*inpainted'):
            self.preview()

    def test_cli_exit_atomic_publication_and_protected_aliases(self):
        import os
        image, _, _ = self.make()
        png = self.root/'render'/'001.png'
        png.parent.mkdir()
        png.write_bytes(image.read_bytes())
        empty = self.root/'unselected'
        empty.mkdir()
        args = ['--input',image,empty,'--rendered',png,'--all']
        report = self.cli(*args,'--out',self.out)
        self.assertEqual(report['pages'][0]['region_count'],1)
        alias = self.root/'junction'
        if os.name == 'nt':
            subprocess.run(['cmd','/c','mklink','/J',str(alias),str(self.raw)],check=True,capture_output=True)
        else:
            alias.symlink_to(self.raw,target_is_directory=True)
        hard = self.root/'hard'
        hard.hardlink_to(image)
        for dest in (self.out,self.raw/'bad',png.parent/'bad',empty/'bad',alias/'sub'/'bad',hard):
            self.assertIn('error',self.cli(*args,'--out',dest,code=2))
        self.assertFalse((self.raw/'sub').exists())
        _, clean, _ = self.make('002')
        clean.write_bytes(b'broken')
        failed = self.root/'new'/'failed'
        self.assertIn('002',self.cli('--input',self.raw,'--out',failed,code=2)['error'])
        self.assertFalse(failed.parent.exists())
        proc = subprocess.run([sys.executable,'-B',str(SCRIPT),'inpaint-preview','--edits','one'],
                              capture_output=True)
        self.assertEqual(proc.returncode,2)
        self.assertIn(b'usage:',proc.stderr)


class MaskRiskPreviewTests(unittest.TestCase):
    setUp = InpaintPreviewTests.setUp
    row = staticmethod(InpaintPreviewTests.row)
    encoded = staticmethod(InpaintPreviewTests.encoded)

    def make(self, stem='001', rows=None, raw=None, mask=None):
        image = self.raw / (stem + '.png')
        raw = raw or Image.new('RGB', (240, 240), 'white')
        raw.save(image)
        body = {'regions': [self.row(self.box)] if rows is None else rows}
        if mask is not None:
            body['mask_raw'] = self.encoded(mask)
        h.atomic_json(h.project(image), body)
        return image, body

    def scan(self, names=None):
        self.out = self.out.with_name(self.out.name + 'x')
        return h.mask_risk_preview([self.raw], self.out, names)

    def cli(self, *args):
        return subprocess.run([sys.executable, '-B', '-X', 'utf8', str(SCRIPT), 'mask-preview', *map(str, args)],
                              encoding='utf8', capture_output=True)

    def test_old_cli_matches_direct_default_grid_crop_and_review(self):
        import inspect
        self.assertEqual(str(inspect.signature(h.mask_preview)), '(inputs, review, out, only_pages=None, bbox=None, grid=50)')
        image, _ = self.make(mask=Image.new('L', (240, 240), 75))
        review = self.root/'review.json'
        h.atomic_json(review, h.pack([image]))
        for mode in ('--input', '--review'):
            for box, grid in ((None, None), ([25, 25, 115, 115], 0)):
                out = self.root/'preview.png'
                args = [mode, image if mode == '--input' else review, '--out', out]
                if box:
                    args += ['--bbox', *box, '--grid', grid]
                result = self.cli(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                expected = out.read_bytes()
                out.unlink()
                direct = h.mask_preview([image] if mode == '--input' else None, review if mode == '--review' else None,
                                        out, bbox=box, grid=50 if grid is None else grid)
                self.assertEqual(json.loads(result.stdout), direct)
                self.assertEqual(expected, out.read_bytes())
                out.unlink()

    def test_incompatible_arguments(self):
        for source, extra in [('--review', []), ('--input', ['--grid', 50]), ('--input', ['--grid', 0]),
                              ('--input', ['--bbox', 0, 0, 4, 4]), ('--input', ['--edits', 'a', 'b', 'c']),
                              ('--input', ['--rendered', 'a']), ('--input', ['--all'])]:
            proc = self.cli(source, self.raw, '--risk', '--out', self.out, *extra)
            self.assertEqual(proc.returncode, 2)
            self.assertIn('usage:', proc.stderr)
            self.assertFalse(proc.stdout or self.out.exists())

    def test_containers_and_mask_validation(self):
        image, body = self.make(mask=Image.new('L', (240, 240), 96))
        row = body['regions'][0]
        data = 'data:image/png;base64,' + body['mask_raw']
        for doc in (body, {str(image): body}, [dict(row, mask_raw=data), row], {str(image): [dict(row, mask_raw=data)]}):
            h.atomic_json(h.project(image), doc)
            self.assertEqual(self.scan()['pages'][0]['project_sha256'], h.digest(h.project(image)))
        ambiguous = [dict(row, mask_raw=data), dict(row, mask_raw=body['mask_raw'])]
        for doc in (ambiguous, dict(body, mask_raw='!'), dict(body, mask_raw=self.encoded(Image.new('L', (1, 1))))):
            h.atomic_json(h.project(image), doc)
            with self.assertRaises(ValueError):
                self.scan()

    def test_empty_page_missing_or_invalid_mask_and_invalid_geometry(self):
        image, _ = self.make(rows=[])
        page = self.scan()['pages'][0]
        self.assertEqual((page['scan_status'], page['region_count'], list(self.out.iterdir())), ('no_regions', 0, []))
        for rows, extra in [([], {'mask_raw': '%'}), ([], {'mask_raw': None}), ([self.row(self.box)], {}),
                            ([self.row((10, 20, 10, 21))], {'mask_raw': self.encoded(Image.new('L', (240, 240)))})]:
            h.atomic_json(h.project(image), dict(regions=rows, **extra))
            with self.assertRaises(ValueError):
                self.scan()
            self.assertFalse(self.out.exists())

    def test_halo_corroboration_inside_box(self):
        for radius in (4, 5, 6):
            for balloon in (True, False):
                raw = Image.new('RGB', (240, 240), 'gray')
                mask = Image.new('L', raw.size)
                raw.paste('white', self.box if balloon else (80-radius, 70-radius, 95+radius, 115+radius))
                raw.paste('black', (80, 70, 95, 115))
                mask.paste(255, (80, 70, 95, 115))
                self.make(raw=raw, mask=mask)
                items = self.scan()['pages'][0]['items']
                self.assertEqual([item['reasons'] for item in items], [] if balloon else [['halo_context']])

    def test_large_mask_over_artwork_and_uniform_balloons(self):
        import numpy as np
        box = (45, 45, 290, 290)
        yy, xx = np.indices((340, 340))
        for solid in (True, False):
            mask = Image.new('L', (340, 340))
            mask.paste(255, box)
            if not solid:
                for x in range(57, 280, 30):
                    mask.paste(0, (x, 45, x+5, 290))
            for uniform in (None, 18, 255):
                raw = (Image.fromarray(np.where((yy+xx)%80 < 48, 35, 190).astype('uint8')).convert('RGB')
                       if uniform is None else Image.new('RGB', mask.size, (uniform,)*3))
                self.make(rows=[self.row(box)], raw=raw, mask=mask)
                items = self.scan()['pages'][0]['items']
                self.assertEqual([i['reasons'] for i in items], [['broad_art_mask']] if uniform is None else [])

    def test_neighbor_ownership_and_page_edge(self):
        raw = Image.new('RGB', (240, 240), 'gray')
        mask = Image.new('L', raw.size)
        raw.paste('white', (0, 10, 14, 85))
        mask.paste(255, (0, 15, 10, 80))
        rows = [self.row((0, 0, 40, 120)), self.row((39, 0, 80, 120)), self.row((39, 0, 80, 120))]
        mask.paste(255, (0, 40, 80, 42))
        self.make(rows=rows, raw=raw, mask=mask)
        page = self.scan()['pages'][0]
        self.assertEqual(page['unassessed_region_ids'], [1, 2])
        self.assertEqual([(i['region_id'], i['crop_bbox'][:2]) for i in page['items']], [(0, [0, 0])])
        # The middle column is equidistant from the two boxes. Ink confined there has no owner.
        mask = Image.new('L', raw.size)
        mask.paste(255, (40, 10, 41, 100))
        self.make(rows=[rows[0], self.row((41, 0, 80, 120))], raw=raw, mask=mask)
        self.assertEqual(self.scan()['pages'][0]['unassessed_region_ids'], [0, 1])

    def test_dash_directions_rejections_and_combined_reasons(self):
        for case in ('v', 'h', 'covered', 'tilt', 'neighbor', 'wide', 'crossing', 'no_end', 'combined'):
            raw = Image.new('RGB', (240, 240), 'white')
            mask = Image.new('L', raw.size)
            rows = [self.row((70, 45, 110, 100), direction='v', angle=6 if case == 'tilt' else 0)]
            if case == 'combined':
                raw.paste('gray', (40, 20, 130, 88))
                raw.paste('white', (74, 51, 95, 85))
                mask.paste(255, (78, 55, 91, 81))
            line = (88, 88, 102 if case == 'wide' else 92, 240 if case == 'no_end' else 177)
            raw.paste('black', line)
            mask.paste(255, line if case == 'covered' else (88, 88, 92, 105))
            if case == 'crossing':
                raw.paste('black', (50, 125, 150, 146))
            if case == 'neighbor':
                rows.append(self.row((85, 140, 110, 165)))
            if case == 'h':
                raw, mask = (im.transpose(Image.Transpose.TRANSPOSE) for im in (raw, mask))
                rows = [self.row((45, 70, 100, 110), direction='h')]
            self.make(rows=rows, raw=raw, mask=mask)
            items = self.scan()['pages'][0]['items']
            if case in ('v', 'h', 'combined'):
                self.assertEqual(len(items), 1)
                self.assertEqual(items[0]['reasons'], (['halo_context'] if case == 'combined' else []) + ['uncovered_dash'])
                axis = 2 if case == 'h' else 3
                self.assertEqual((items[0]['evidence_bbox'][axis], items[0]['crop_bbox'][axis]), (177, 225))
            else:
                self.assertFalse(items, case)

    def test_natural_order_and_collisions(self):
        for stem in ('10', '2', 'Ab'):
            self.make(stem, rows=[])
        self.assertEqual([p['page'] for p in self.scan(['ab','2','10'])['pages']], ['2','10','Ab'])
        for names in (['ab','AB'], ['none'], []):
            with self.assertRaises(ValueError):
                self.scan(names)
        (self.raw/'ab.bmp').write_bytes((self.raw/'Ab.png').read_bytes())
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            self.scan(['2'])

    def test_biaxial_tiles_exact_pixels_and_packing_across_pages(self):
        import numpy as np
        dims = (795, 2440)
        yy, xx = np.indices(dims[::-1])
        raw = Image.fromarray(np.where((yy+xx)%80 < 48, 30, 190).astype('uint8')).convert('RGB')
        mask = Image.new('L', dims)
        box = (10, 10, 785, 2430)
        mask.paste(83, box)
        self.make('2', rows=[self.row(box)], raw=raw, mask=mask)
        small = (10, 10, 240, 240)
        small_mask = Image.new('L', (250, 250))
        small_mask.paste(83, small)
        self.make('10', rows=[self.row(small)], raw=raw.crop((0, 0, 250, 250)), mask=small_mask)
        report = self.scan()
        self.assertEqual(report['schema'], 'scanlation.mask-risk-preview.v1')
        self.assertEqual(report['columns'], ['RAW', 'RAW+MASK'])
        overlay = raw.copy()
        overlay.paste((255, 30, 42), mask=mask.point(lambda v: (v*116+127)//255))
        item, last = (page['items'][0] for page in report['pages'])
        self.assertEqual(item['tiles'][-1]['sheet'], last['tiles'][0]['sheet'])
        self.assertEqual(item['crop_bbox'], [0, 0, *dims])
        self.assertEqual(len(item['tiles']), 4)
        seen = np.zeros(dims[::-1], dtype='uint8')
        for tile in item['tiles']:
            x, y, r, b = tile['src_bbox']
            w, ht = r-x, b-y
            self.assertLessEqual(w, 765)
            self.assertLessEqual(ht, 2360)
            seen[y:b,x:r] += 1
            sheet = report['sheets'][tile['sheet']-1]
            self.assertEqual(pathlib.Path(sheet['path']).name, f"mask-risk-{tile['sheet']:03}.png")
            with Image.open(sheet['path']) as png:
                self.assertEqual(png.size, (sheet['width'], sheet['height']))
                self.assertTrue(png.width <= 1536 and png.height <= 2400)
                for i, view in enumerate((raw, overlay)):
                    left, top = 1+i*(w+4), tile['row_y']+36
                    self.assertEqual(png.crop((left,top,left+w,top+ht)).tobytes(), view.crop((x,y,r,b)).tobytes())
                    self.assertEqual(png.getpixel((left-1,top)), (90,90,90))
        self.assertTrue((seen == 1).all())

    def test_safe_publication_and_cli_exit(self):
        from unittest.mock import patch
        import os
        image, _ = self.make(rows=[])
        args = ['--risk', '--input', self.raw, '--out']
        proc = self.cli(*args, self.out)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)['sheets'], [])
        alias, loop = self.root/'alias', self.root/'loop'
        for link, target in ((alias, self.raw), (loop, loop)):
            if os.name == 'nt':
                subprocess.run(['cmd','/c','mklink','/J',str(link),str(target)], check=True, capture_output=True)
                self.addCleanup(link.rmdir)
            else:
                link.symlink_to(target, target_is_directory=True)
                self.addCleanup(link.unlink)
        for dest in (self.out, self.raw/'bad', alias/'bad', loop/'bad', h.project(image).parent/'bad'):
            proc = self.cli(*args, dest)
            self.assertEqual(proc.returncode, 2)
            self.assertIn('error', json.loads(proc.stderr))
        failed = self.root/'failed'
        for changed in (image, h.project(image)):
            original = changed.read_bytes()
            with patch.object(h, 'inpaint_sheets', side_effect=lambda *a: changed.write_bytes(original+b' ')):
                with self.assertRaisesRegex(ValueError, 'changed'):
                    h.mask_risk_preview([image], failed)
            changed.write_bytes(original)
            self.assertFalse(failed.exists())
        # Both scans reach publication with valid empty results.
        from concurrent.futures import ThreadPoolExecutor
        import threading
        barrier = threading.Barrier(2)
        def simultaneous(*args):
            barrier.wait(timeout=10)
            return []
        with patch.object(h, 'inpaint_sheets', side_effect=simultaneous), ThreadPoolExecutor(2) as pool:
            scans = [pool.submit(h.mask_risk_preview, [image], failed) for _ in range(2)]
            self.assertEqual(sum(f.exception() is None for f in scans), 1)
            self.assertEqual(list(failed.iterdir()), [])
        failed.rmdir()
        self.make('999')
        proc = self.cli(*args, failed)
        self.assertEqual(proc.returncode, 2)
        self.assertIn('999', json.loads(proc.stderr)['error'])
        self.assertFalse(failed.exists())

    def test_postrender_keeps_independent_selection(self):
        image, _ = self.make(mask=Image.new('L', (240, 240), 255))
        before = (h.digest(image), h.digest(h.project(image)))
        self.assertFalse(self.scan()['pages'][0]['items'])
        folder = h.project(image).parent.parent/'inpainted'
        folder.mkdir()
        clean = folder/'001_inpainted.png'
        base = Image.new('RGB', (240, 240), 'white')
        base.paste('black', (61, 70, 90, 71))
        base.save(clean)
        rendered = self.root/'rendered'/'001.png'
        rendered.parent.mkdir()
        rendered.write_bytes(image.read_bytes())
        after = h.inpaint_preview([image], self.root/'post', rendered=[rendered])
        item, = after['pages'][0]['items']
        self.assertEqual(item['region_id'], 0)
        self.assertIn('clean_fine_line', item['reasons'])
        clean.write_bytes(b'invalid clean image')
        self.assertFalse(self.scan()['pages'][0]['items'])
        self.assertEqual(before, (h.digest(image), h.digest(h.project(image))))
        self.assertEqual(clean.read_bytes(), b'invalid clean image')



class ColumnDecisionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        raw = self.root/'raw'
        raw.mkdir()
        self.image = raw/'001.png'
        Image.new('L',(130,120),255).save(self.image)
        self.path = h.project(self.image)
        def box(x,y):
            return [[x,y],[x+15,y],[x+15,y+50],[x,y+50]]
        self.group = dict(region(),direction='v',lines=[box(95,5),box(76,5),box(57,6),box(30,24),box(11,24)],
                          texts=['原','文','一','二','三'], translation='那我[BR]怎么办⁉[BR]你买⁉',alignment='left')
        self.doc = dict(regions=[self.group],mask_raw=base64.b64encode(self.image.read_bytes()).decode())
        h.atomic_json(self.path,self.doc)
        self.review = h.pack([self.image])
        self.row = self.review['pages'][0]['regions'][0]
        self.parts = [dict(bbox=[56,4,115,62],translation='怎么办⁉'),
                      dict(bbox=[10,20,52,85],translation='你买⁉')]
        self.output = self.root/'receipts'

    def test_pending_columns_all_pages_block_before_any_write(self):
        second = self.image.with_name('002.png')
        second.write_bytes(self.image.read_bytes())
        h.atomic_json(h.project(second),self.doc)
        pack = h.pack([self.image,second])
        pack['pages'][0]['regions'][0]['split'] = self.parts
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError,'002.*0'):
            h.apply(pack,record_edits=True)
        self.assertEqual(before,self.path.read_bytes())
        self.assertFalse(h.applied_marker(self.image).exists())
        self.assertFalse(pathlib.Path(str(self.path)+'.bak').exists())

    def test_pending_columns_cannot_disappear_with_omission_or_direction_change(self):
        for row in [None,dict(direction='h'),dict(angle=12),dict(action='keep_original'),
                    dict(column_reason='　 '),dict(column_reason=True),dict(alignment='left')]:
            edit=copy.deepcopy(self.review)
            edit['pages'][0]['regions'] = [] if row is None else [dict(row,region_id=0)]
            with self.subTest(row=row), self.assertRaisesRegex(ValueError,'column'):
                h.apply(edit)
        self.assertEqual(h.read_json(self.path),self.doc)

    def test_pending_columns_preview_does_not_mutate_and_shows_source_id(self):
        f=self.root/'edits.json'
        h.atomic_json(f,self.review)
        preview=h.mask_preview(None,f,self.root/'preview.png')['pages'][0]
        self.assertEqual(preview.get('pending_columns'),[dict(region_id=0,right_columns=3,total_columns=5)])
        self.assertEqual(h.read_json(self.path),self.doc)

    def test_pending_columns_require_two_populated_sides(self):
        a,b=self.parts
        for bad in [[a],[a,a],[b,a],[a,dict(b,translation=' ')],
                    [a,dict(b,bbox=[58,32,113,70])],[a,dict(b,bbox=[5,96,28,113])]]:
            self.row['split']=bad
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError,'column'):
                h.apply(self.review,record_edits=True)
        self.assertEqual(h.read_json(self.path),self.doc)

    def test_pending_columns_split_receipt_preserves_mask_and_order(self):
        self.row['split']=self.parts
        out=h.apply(self.review,record_edits=True)
        self.assertEqual(out['pages'][0].get('column_reviews'),[
            dict(region_id=0,right_columns=3,total_columns=5,action='split',output_ids=[0,1],
                 bounds=[11,5,110,74,57,45])])
        doc=h.read_json(self.path)
        self.assertEqual(doc['mask_raw'],self.doc['mask_raw'])
        self.assertEqual([r['translation']for r in doc['regions']],['怎么办⁉','你买⁉'])

    def test_pending_columns_exception_is_per_region_and_requires_evidence(self):
        self.doc['regions'].append(copy.deepcopy(self.group))
        h.atomic_json(self.path,self.doc)
        review=h.pack([self.image])
        review['pages'][0]['regions'][0]['column_reason']='同一段说明排在斜边内'
        with self.assertRaisesRegex(ValueError,'column'):
            h.apply(review,record_edits=True)
        review['pages'][0]['regions'][1]['column_reason']='单个说明框内的连续正文'
        with self.assertRaisesRegex(ValueError,'record-edits'):
            h.apply(review)

    def test_pending_columns_acceptance_and_resume_check_unresolved_legacy(self):
        from page_evidence import record_page,next_stage,receipt_path
        record_page(self.output,self.image,'needs_review',png=self.image,rounds=2,note='待人工分组')
        path=receipt_path(self.output,self.image)
        saved=h.read_json(path)
        with self.assertRaisesRegex(ValueError,'column'):
            record_page(self.output,self.image,'accepted',png=self.image,note='都看过了')
        self.assertEqual(saved,h.read_json(path))
        self.assertEqual(next_stage(self.output,self.image),'report_issue')
        h.atomic_json(path,dict(saved,stage='accepted'))
        self.assertNotEqual(next_stage(self.output,self.image),'complete')
        self.assertTrue(h.pack([self.image],only_missing_output=self.output)['pages'])

    def test_pending_columns_explanation_survives_renumbering_but_not_changed_source(self):
        from page_evidence import record_page,next_stage
        self.doc['regions'].insert(0,region())
        h.atomic_json(self.path,self.doc)
        pack=h.pack([self.image])
        a,b=pack['pages'][0]['regions']
        a['action']='keep_original'
        b['column_reason']='单泡中连续的斜排说明，换列避开弧线'
        out=h.apply(pack,record_edits=True)
        self.assertEqual(out['pages'][0].get('column_reviews',[{}])[0].get('output_ids'),[0])
        record_page(self.output,self.image,'accepted',png=self.image)
        self.assertEqual(next_stage(self.output,self.image),'complete')
        doc=h.read_json(self.path)
        doc['regions'][0]['translation']='换过的另一段'
        h.atomic_json(self.path,doc)
        with self.assertRaisesRegex(ValueError,'column'):
            record_page(self.output,self.image,'accepted',png=self.image)
        doc['regions'][0]['translation']=self.group['translation']
        h.atomic_json(self.path,doc)
        Image.new('L',(130,120),240).save(self.image)
        with self.assertRaisesRegex(ValueError,'column'):
            record_page(self.output,self.image,'accepted',png=self.image)

    def test_pending_columns_qc_blocks_even_without_strict(self):
        cmd=[sys.executable,'-B','-X','utf8',str(SCRIPT),'qc-check','--input',str(self.image)]
        res=subprocess.run(cmd,capture_output=True)
        self.assertEqual(res.returncode,1)
        self.assertIn('column',json.loads(res.stdout)['pages'][0]['errors'][0])
        self.row['column_reason']='同一张告示中的连续两段文字'
        h.apply(self.review,record_edits=True)
        self.assertEqual(subprocess.run(cmd,capture_output=True).returncode,0)

    def test_pending_columns_seam_straddling_duplicate_does_not_count(self):
        a,b=self.parts
        self.row['split']=[dict(a,bbox=[12,5,104,80]),dict(b,bbox=[7,5,94,80])]
        with self.assertRaisesRegex(ValueError,'column'):
            h.apply(self.review,record_edits=True)

    def test_pending_columns_exception_survives_verified_vertical_spelling_only(self):
        from page_evidence import record_page
        self.row.update(column_reason='同一气泡中连续独白，右边避开人物轮廓',translation='等等…')
        h.apply(self.review,record_edits=True)
        doc=h.read_json(self.path)
        doc['regions'][0].update(translation='等等︙',translation_raw='等等…')
        h.atomic_json(self.path,doc)
        record_page(self.output,self.image,'accepted',png=self.image)
        doc['regions'][0]['translation']='不等︙'
        h.atomic_json(self.path,doc)
        with self.assertRaisesRegex(ValueError,'column'):
            record_page(self.output,self.image,'accepted',png=self.image)

    def test_pending_columns_explanation_cannot_move_with_changed_source_lines(self):
        from page_evidence import record_page
        self.row['column_reason']='同框旁白，末列避开插画'
        h.apply(self.review,record_edits=True)
        doc=h.read_json(self.path)
        for quad in doc['regions'][0]['lines']:
            for xy in quad:
                xy[0]+=1
        h.atomic_json(self.path,doc)
        with self.assertRaisesRegex(ValueError,'column'):
            record_page(self.output,self.image,'accepted',png=self.image)



    def test_pending_columns_reject_implicit_inheritance_and_gap_only_boxes(self):
        a,b=self.parts
        for bad in [[dict(bbox=a['bbox']),b],[a,dict(bbox=b['bbox'])],[a,b,b],
                    [dict(a,bbox=[52,15,55,35]),dict(b,bbox=[47,15,50,35])]]:
            h.atomic_json(self.path,self.doc)
            self.row['split']=bad
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError,'column'):
                h.apply(self.review,record_edits=True)
        h.atomic_json(self.path,self.doc)
        self.row['split']=[dict(a,translation='啊'),dict(b,translation='啊')]
        h.apply(self.review,record_edits=True)

    def test_pending_columns_exception_rechecks_even_if_hint_disappears(self):
        from page_evidence import record_page
        self.row['column_reason']='一张告示分两排'
        h.apply(self.review,record_edits=True)
        original=h.read_json(self.path)
        rich={'format':'richtext.v1','blocks':[{'type':'paragraph','inlines':[{'type':'text','text':'换了内容'}]}]}
        for fields in [dict(direction='h'),dict(angle=7),dict(lines=region()['lines']),dict(text='其他文字'),
                       dict(translation_rich=rich)]:
            doc=copy.deepcopy(original)
            doc['regions'][0].update(fields)
            h.atomic_json(self.path,doc)
            with self.subTest(fields=fields), self.assertRaisesRegex(ValueError,'column'):
                record_page(self.output,self.image,'accepted',png=self.image)

    def test_pending_columns_legal_fold_keeps_warning_and_single_decision(self):
        self.row.update(translation='让我想想',column_reason='一个圆泡内的连续短句')
        baseline=self.root/'ocr.json'
        h.create_ocr_baseline([self.image],None,baseline)
        applied=self.root/'applied.json'
        h.atomic_json(applied,h.apply(self.review,record_edits=True))
        pre=self.root/'pre.json'
        h.atomic_json(pre,h.baseline_qc([self.image],None,baseline,[applied],None))
        doc=h.read_json(self.path)
        doc['regions'][0].update(translation='让我[BR]想想',translation_raw='让我[BR]想想')
        h.atomic_json(self.path,doc)
        q=h.baseline_qc([self.image],None,baseline,[],pre)['pages'][0]
        self.assertEqual(q['errors'],[])
        self.assertTrue(any('inserted [BR]' in w for w in q['warnings']))

    def test_pending_columns_marker_cannot_be_substituted_after_acceptance(self):
        from page_evidence import record_page,next_stage
        self.row['column_reason']='同一气泡，连续的语句'
        h.apply(self.review,record_edits=True)
        record_page(self.output,self.image,'accepted',png=self.image)
        marker=h.applied_marker(self.image)
        old=h.read_json(marker)
        for key in ['apply_id','after_sha256']:
            h.atomic_json(marker,dict(old,**{key:'0'*len(old[key])}))
            with self.subTest(key=key):
                self.assertNotEqual(next_stage(self.output,self.image),'complete')
                with self.assertRaisesRegex(ValueError,'column'):
                    record_page(self.output,self.image,'accepted',png=self.image)

    def test_pending_columns_merge_requires_a_decision_on_new_output(self):
        a,b=copy.deepcopy(self.group),copy.deepcopy(self.group)
        a['lines']=a['lines'][:3]
        b['lines']=b['lines'][3:]
        h.atomic_json(self.path,dict(self.doc,regions=[a,b]))
        pack=h.pack([self.image])
        target,source=pack['pages'][0]['regions']
        source['merge_into']=0
        before=self.path.read_bytes()
        with self.assertRaisesRegex(ValueError,'column'):
            h.apply(pack,record_edits=True)
        self.assertEqual(before,self.path.read_bytes())
        target['column_reason']='同一块告示的两组说明文字'
        out=h.apply(pack,record_edits=True)
        self.assertEqual(out['pages'][0]['column_reviews'][0]['output_ids'],[0])
        from page_evidence import record_page
        record_page(self.output,self.image,'accepted',png=self.image)

    def test_pending_columns_merge_binds_removed_group_to_recipient(self):
        h.atomic_json(self.path,dict(self.doc,regions=[self.group,dict(region(119),direction='h')]))
        pack=h.pack([self.image])
        source,target=pack['pages'][0]['regions']
        source.update(merge_into=1,column_reason='告示上方为横排标题')
        out=h.apply(pack,record_edits=True)
        item=out['pages'][0]['column_reviews'][0]
        self.assertEqual(item['output_ids'],[0])
        self.assertEqual(item['action'],'merge')



    def test_pending_columns_prior_exception_requires_new_decision_after_direction_change(self):
        self.row.update(direction='h',column_reason='横排说明卡，标题和正文为一组')
        h.apply(self.review,record_edits=True)
        new=h.pack([self.image])
        r=new['pages'][0]['regions'][0]
        r['translation']='新的文字'
        with self.assertRaisesRegex(ValueError,'column'):
            h.apply(new,record_edits=True)
        r['column_reason']='仍在同一张说明卡内'
        h.apply(new,record_edits=True)

    def test_pending_columns_no_unrecorded_split_after_exception(self):
        self.row['column_reason']='同一气泡内的短句'
        h.apply(self.review,record_edits=True)
        fresh=h.pack([self.image])
        fresh['pages'][0]['regions'][0]['split']=self.parts
        before=self.path.read_bytes()
        with self.assertRaisesRegex(ValueError,'record-edits'):
            h.apply(fresh)
        self.assertEqual(before,self.path.read_bytes())
        h.apply(fresh,record_edits=True)

    def test_pending_columns_split_cannot_collapse_after_render(self):
        from page_evidence import record_page
        self.row['split']=self.parts
        h.apply(self.review,record_edits=True)
        raw=h.read_json(self.path)
        record_page(self.output,self.image,'accepted',png=self.image)
        for field in ('center','lines'):
            doc=copy.deepcopy(raw)
            doc['regions'][1][field]=doc['regions'][0][field]
            h.atomic_json(self.path,doc)
            with self.subTest(field=field), self.assertRaisesRegex(ValueError,'column'):
                record_page(self.output,self.image,'accepted',png=self.image)

    def test_pending_columns_split_survives_style_repair_and_cannot_remerge_silently(self):
        from page_evidence import record_page
        self.row['split']=self.parts
        h.apply(self.review,record_edits=True)
        fresh=h.pack([self.image])
        fresh['pages'][0]['regions'][0]['font_size']=23
        h.apply(fresh,record_edits=True)
        record_page(self.output,self.image,'accepted',png=self.image)
        revise=h.pack([self.image])
        revise['pages'][0]['regions'][1]['merge_into']=0
        with self.assertRaisesRegex(ValueError,'column'):
            h.apply(revise,record_edits=True)



class LayoutHintTests(unittest.TestCase):
    @staticmethod
    def block(xs,ys):
        lines = [[[x,y],[x+24,y],[x+24,y+120],[x,y+120]] for x,y in zip(xs,ys)]
        return dict(direction='v',lines=lines)
    @staticmethod
    def line(x,n,t='普通对白'):
        return dict(direction='v',center=[x,60],font_size=n,translation=t,font_family='same')
    def test_double_three_columns(self):
        r=self.block([156,128,100,66,38,10],[0,2,1,26,27,26])
        self.assertEqual(h.column_hints([r]),[dict(region_id=0,right_columns=3,total_columns=6)])
    def test_single_even_block(self):
        self.assertFalse(h.column_hints([self.block([160,130,100,50,20],[0]*5)]))
    def test_one_plus_two_needs_review(self):
        r=self.block([86,40,12],[0,23,24])
        self.assertEqual(h.column_hints([r])[0]['right_columns'],1)
    def test_short_ordinary_line(self):
        self.assertFalse(h.column_hints([self.block([68,40,12],[0,22,23])]))
    def test_horizontal_and_slanted(self):
        r=self.block([104,76,40,12],[0,1,24,24])
        self.assertFalse(h.column_hints([dict(r,angle=-12),dict(r,direction='h')]))
    def test_nearby_sizes_not_edited(self):
        import numpy as np
        a=[self.line(60,23),self.line(176,32)]
        prior=copy.deepcopy(a)
        self.assertEqual(h.size_hints(a,np.full((120,220),255)),[dict(region_ids=[0,1],sizes=[23,32])])
        self.assertEqual(a,prior)
    def test_panel_border_or_distant(self):
        import numpy as np
        background=np.full((120,440),255)
        background[:,99:101]=0
        self.assertFalse(h.size_hints([self.line(60,20),self.line(160,32)],background))
        self.assertFalse(h.size_hints([self.line(130,20),self.line(390,32)],background))
    def test_independent_punctuation_or_different_font(self):
        import numpy as np
        for r in (self.line(90,45,'⁉'),dict(self.line(90,45),font_family='bold')):
            self.assertFalse(h.size_hints([self.line(50,25),r],np.full((120,140),255)))
    def test_invalid_center_and_unknown_size(self):
        import numpy as np
        for r in (dict(self.line(100,42),center=None),self.line(100,None),self.line(-1,45)):
            self.assertFalse(h.size_hints([self.line(50,25),r],np.full((120,140),255)))
    def test_replaced_drops_twice(self):
        a=dict(region_id=6,bbox=[0,0,110,136],translation='什么关系？',reason='structural replacement')
        for x,y in [(26,20),(20,19)]:
            self.assertEqual(h.refit_hints([dict(a,current=x)],[dict(a,current=y)]),[dict(region_id=6,before=x,after=y)])
    def test_do_not_infer_source_for_moved_repeat_or_changed_text(self):
        a=dict(region_id=0,bbox=[0,0,40,50],translation='转呀',current=25,reason='no unique exact OCR box')
        b=dict(a,current=19)
        for old in ([a,a],[dict(a,bbox=[0,1,40,50])],[dict(a,translation='转吧')]):
            self.assertFalse(h.refit_hints(old,[b]))
    def test_unchanged_larger_or_regular(self):
        a=dict(region_id=1,bbox=[0,0,88,100],translation='米露',current=23)
        for b in (dict(a,current=19),dict(a,reason='structural replacement'),dict(a,current=28,reason='structural replacement')):
            self.assertFalse(h.refit_hints([a],[b]))


    def test_previous_without_size_is_not_an_error(self):
        r=dict(region_id=1,bbox=[2,3,4,5],translation='米露',reason='structural replacement')
        self.assertFalse(h.refit_hints([r],[dict(r,current=26)]))
        self.assertFalse(h.refit_hints([dict(r,current=26)],[r]))
    def test_mirrored_short_pause(self):
        self.assertEqual(h.column_hints([self.block([84,56,12],[1,0,24])])[0]['right_columns'],2)
    def test_isolated_dot_does_not_block_a_pair(self):
        import numpy as np
        clean=np.full((120,220),255)
        clean[60,90]=0
        self.assertTrue(h.size_hints([self.line(60,23),self.line(176,32)],clean))


if __name__=='__main__': unittest.main()
