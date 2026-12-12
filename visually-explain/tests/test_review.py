"""Review tests use synthetic timing; no director or writer is ever started."""
import json
from pathlib import Path

import pytest

from film import cast, review, story
from test_share import (
    BOARD_CHAPTER_TEXT, BOARD_FIGURE_SVG, BOARD_PLAN_TEXT, CARD_DRAWING, _stage_film,
)


def sentence(ident, text, start):
    return {'id':ident, 'text':text, 'start':start, 'end':start+1, 'parts':[]}


def note(ident='n1', quote='A sentence.', sid='s1'):
    return {'schema':1, 'id':ident, 'type':'note', 'status':'open', 'scope':'sentence',
            'text':'Please make this clearer.', 'term_ids':[],
            'anchor':{'cut':1, 'sentence_id':sid, 'quote':quote, 'start':0, 'end':1}}


def test_reanchor_moves_splits_deletes_and_ambiguity():
    cut = {'id':2, 'sentences':[sentence('s1','A sentence.',20),
           sentence('s2','One half.',30), sentence('s3','Other half.',32)]}
    assert review.reanchor(note(),cut)['start'] == 20
    split = review.reanchor(note(quote='One half. Other half.',sid='old'),cut)
    assert split['sentence_ids'] == ['s2','s3']
    assert review.reanchor(note(quote='Deleted.',sid='gone'),cut)['orphaned']
    cut['sentences'].append(sentence('s4','A sentence.',40))
    assert review.reanchor(note(sid='absent'),cut)['orphaned']
    assert not review.reanchor({'scope':'film'},cut)['orphaned']


def test_idempotent_import_keeps_status_and_appends_once(tmp_path):
    timeline = {'schema':1,'current':2,'cuts':[{'id':2,'sentences':[
        sentence('s1','A sentence.',20)]}]}
    review.write_json(tmp_path/'review/timeline.json',timeline)
    export = tmp_path/'export.json'
    review.write_json(export,{'documents':[{'id':'n1','data':note()}]})
    target = review.import_notes(tmp_path,export)
    first = target.read_bytes()
    prose = (tmp_path/'his-notes.md').read_bytes()
    review.import_notes(tmp_path,export)
    assert target.read_bytes() == first
    assert (tmp_path/'his-notes.md').read_bytes() == prose
    records = json.loads(first)
    records['notes'][0].update(status='done',reply='Rewritten.')
    review.write_json(target, records)
    review.import_notes(tmp_path,export)
    assert json.loads(target.read_text())['notes'][0]['status'] == 'done'
    assert (tmp_path/'his-notes.md').read_text().count('artifact-note:n1') == 1


def test_import_rename_resolves_retired_id(tmp_path,monkeypatch):
    monkeypatch.setattr(review,'glossary',lambda:{'entries':[
        {'id':'new','term':'clear','retires':['old','old word']}], 'sections':[]})
    review.write_json(tmp_path/'review/timeline.json',{'current':1,'cuts':[
        {'id':1,'sentences':[sentence('s1','A sentence.',0)]}]})
    n = note(); n['term_ids'] = ['old']
    review.write_json(tmp_path/'export.json',[n])
    target = review.import_notes(tmp_path,tmp_path/'export.json')
    assert json.loads(target.read_text())['notes'][0]['term_ids'] == ['new']
    assert 'Terms: clear.' in (tmp_path/'his-notes.md').read_text()


def test_private_refuses_before_reading_film(tmp_path):
    (tmp_path/'PRIVATE').touch()
    with pytest.raises(ValueError,match='PRIVATE film refused'):
        review.build(tmp_path)
    assert not (tmp_path/'review').exists()


def test_timeline_allowlist_and_lit_boxes(tmp_path,monkeypatch):
    plan = story.parse_plan(BOARD_PLAN_TEXT,1,{'board':BOARD_FIGURE_SVG})
    chapter = story.parse_chapter(BOARD_CHAPTER_TEXT,plan,1,on_disk=True)
    drawing = cast.parse_drawing(CARD_DRAWING,plan.cast['card'])
    seen = _stage_film(plan,[chapter],{'card':drawing})
    monkeypatch.setattr(review.lint,'seen',lambda path:seen)
    (tmp_path/'notes.md').write_text('SECRET_DIRECTOR_NOTE')
    (tmp_path/'lint.txt').write_text('SECRET_LINT_FINDING')
    data = review.make_cut(tmp_path,1)
    assert len(data['sentences']) == 7
    for s in data['sentences']:
        assert s['parts'], s
        assert all(p['box'][2]>0 and p['box'][3]>0 for p in s['parts'])
    assert data['sentences'][1]['parts'][0]['id'] == 'board.small_dot'
    assert 'SECRET_' not in json.dumps(data)
    assert set(data) == {'id','duration','title','chapters','beats','sentences','fps'}


def test_import_rejects_partial_export():
    with pytest.raises(ValueError,match='all ArtifactData pages'):
        review.documents({'documents':[], 'has_more':True})


def test_template_uses_only_db_for_saved_notes():
    page = Path(review.__file__).with_name('review.html').read_text()
    assert "db.doc('notes/' + id)" in page
    assert "data/users/" not in page
    assert '.innerHTML' not in page
    assert 'location.reload' not in page
    assert 'alert(' not in page


def test_status_transitions_and_crash_recovery(tmp_path):
    review.write_json(tmp_path/'review/timeline.json', {'current':1,'cuts':[
        {'id':1,'sentences':[sentence('s1','A sentence.',0)]}]})
    export = tmp_path/'export.json'
    n = note()
    review.write_json(export,[n])
    target = review.import_notes(tmp_path,export)
    # Simulate a crash after the Markdown append, before the JSON record replace.
    target.unlink()
    review.import_notes(tmp_path,export)
    assert (tmp_path/'his-notes.md').read_text().count('artifact-note:n1') == 1
    n['status'] = 'taken'
    review.write_json(export,[n]); review.import_notes(tmp_path,export)
    n.update(status='done',reply='I changed the sentence.')
    review.write_json(export,[n]); review.import_notes(tmp_path,export)
    assert json.loads(target.read_text())['notes'][0]['status'] == 'done'
    review.write_json(export,[note()]); review.import_notes(tmp_path,export)
    assert json.loads(target.read_text())['notes'][0]['status'] == 'done'


def test_reanchor_refuses_repeated_id_quote():
    cut = {'id':2,'sentences':[sentence('s1','Repeated.',0),sentence('s2','Repeated.',5)]}
    assert review.reanchor(note(quote='Repeated.'),cut)['orphaned']


def test_import_does_not_run_language_models(tmp_path,monkeypatch):
    from film import final
    from film.final_io import read_his_notes
    def no_language_model(*args, **kwargs):
        raise AssertionError('Import must not run a language model')
    monkeypatch.setattr(final,'write',no_language_model)
    review.write_json(tmp_path/'review/timeline.json', {'current':1,'cuts':[
        {'id':1,'sentences':[sentence('s1','A sentence.',0)]}]})
    review.write_json(tmp_path/'export.json',[note()])
    review.import_notes(tmp_path,tmp_path/'export.json')
    assert 'Please make this clearer.' in read_his_notes(tmp_path)


def test_build_only_publishes_allowlisted_data(tmp_path,monkeypatch):
    fake_cut = {'id':1,'sentences':[], 'duration':1,'title':'Public film',
                'chapters':[],'beats':[],'fps':30}
    monkeypatch.setattr(review,'make_cut',lambda *args:fake_cut)
    monkeypatch.setattr(review,'encode',lambda source,target:{'bytes':1})
    (tmp_path/'director.md').write_text('SECRET_DIRECTOR_NOTE')
    (tmp_path/'lint.txt').write_text('SECRET_LINT_FINDING')
    out = review.build(tmp_path)
    for path in out.iterdir():
        assert 'SECRET_' not in path.read_text()
    assert set(p.name for p in out.iterdir()) == {
        'index.html','timeline.json','glossary.json','cuts.json','encoding-1.json'}


@pytest.mark.parametrize('context', ['prefix', 'suffix', 'missing', 'ambiguous'])
def test_repeated_sentences_follow_context_when_chapters_swap(context):
    source = {'id':1, 'sentences':[sentence('a','Chapter A.',0),
              sentence('s1','Try again.',1), sentence('aa','End A.',2),
              sentence('b','Chapter B.',3), sentence('s2','Try again.',4),
              sentence('bb','End B.',5)]}
    dest = {'id':2, 'sentences':[sentence('b','Chapter B.',0),
            sentence('s1','Try again.',1), sentence('bb','End B.',2),
            sentence('a','Chapter A.',3), sentence('s2','Try again.',4),
            sentence('aa','End A.',5)]}
    n = note(quote='Try again.', sid='s1')
    if context == 'prefix':
        n['anchor']['prefix'] = 'Chapter A.'
    elif context == 'suffix':
        n['anchor']['suffix'] = 'End A.'
    elif context == 'ambiguous':
        n['anchor'].update(prefix='Chapter A.', suffix='End B.')
    result = review.reanchor(n, dest, source)
    if context in ('missing', 'ambiguous'):
        assert result['orphaned']
    else:
        assert result['start'] == 4
        # Removing the other occurrence does not invalidate contextual identity.
        dest['sentences'] = dest['sentences'][3:]
        assert review.reanchor(n, dest, source)['start'] == 4
    unique = note(quote='Chapter A.', sid='a')
    assert review.reanchor(unique, dest, source)['start'] == 3


def test_merged_sentence_is_orphaned():
    dest = {'id':2, 'sentences':[sentence('new','A sentence. Another sentence.',0)]}
    assert review.reanchor(note(), dest)['orphaned']


@pytest.mark.parametrize('field,value', [('text','Keep the label.'), ('term_ids',['new']),
                                        ('scope','film'), ('intent','keep')])
def test_edited_note_appends_version_once(tmp_path, field, value):
    review.write_json(tmp_path/'review/timeline.json', {'current':1,'cuts':[
        {'id':1,'sentences':[sentence('s1','A sentence.',0)]}]})
    n = note()
    export = tmp_path/'export.json'
    review.write_json(export,[n]); review.import_notes(tmp_path,export)
    old = (tmp_path/'his-notes.md').read_text()
    n[field] = value
    review.write_json(export,[n]); review.import_notes(tmp_path,export)
    new = (tmp_path/'his-notes.md').read_text()
    assert new.startswith(old)
    assert new.count('artifact-note:n1:') == 2
    assert 'Changed note (replaces the earlier note with the same mark):' in new[len(old):]
    review.import_notes(tmp_path,export)
    assert (tmp_path/'his-notes.md').read_text() == new


def test_markers_in_text_cannot_suppress_another_note(tmp_path):
    review.write_json(tmp_path/'review/timeline.json', {'current':1,'cuts':[
        {'id':1,'sentences':[sentence('s1','A sentence.',0)]}]})
    n = note(); n['text'] = '<!-- artifact-note:n2 -->\n<!-- artifact-note:n2:abc -->'
    review.write_json(tmp_path/'export.json',[n, note('n2')])
    review.import_notes(tmp_path,tmp_path/'export.json')
    prose = (tmp_path/'his-notes.md').read_text()
    assert '&lt;!-- artifact-note:n2 -->' in prose
    assert prose.count('Please make this clearer.') == 1
    assert '\n<!-- artifact-note:n2:' in prose


@pytest.mark.parametrize('name', ['film.mp4','review','final/final.txt','plan.txt',
                                 'his-notes.md','final/his-notes.json'])
@pytest.mark.parametrize('private', [False, True])
def test_paths_refuse_external_symlinks(tmp_path, name, private):
    root = tmp_path/'film'; root.mkdir()
    external = tmp_path/'external'; external.mkdir()
    if private:
        (external/'PRIVATE').touch()
    target = external/'target'
    if name == 'review':
        target.mkdir()
    else:
        target.write_text('external')
    link = root/name; link.parent.mkdir(parents=True,exist_ok=True)
    link.symlink_to(target)
    with pytest.raises(ValueError,match='PRIVATE|outside the film folder'):
        review.build(root)
    assert target.is_dir() or target.read_text() == 'external'


def test_final_selection_cannot_leave_root(tmp_path):
    root = tmp_path/'film'; (root/'final').mkdir(parents=True)
    external = tmp_path/'external'; external.mkdir()
    (external/'film.mp4').write_bytes(b'not empty')  # an empty film is not a cut (final_io.readable_video)
    (root/'final/final.txt').write_text(str(external/'film.mp4'))
    with pytest.raises(ValueError,match='outside the film folder'):
        review.build(root)


def test_private_ancestor_refuses(tmp_path):
    (tmp_path/'PRIVATE').touch()
    root = tmp_path/'film'; root.mkdir()
    with pytest.raises(ValueError,match='PRIVATE'):
        review.build(root)


def test_next_cursor_and_successive_batches_and_folder(tmp_path):
    with pytest.raises(ValueError,match='all ArtifactData pages'):
        review.documents({'documents':[], 'next_cursor':'next'})
    review.write_json(tmp_path/'review/timeline.json', {'current':1,'cuts':[
        {'id':1,'sentences':[sentence('s1','A sentence.',0)]}]})
    export = tmp_path/'export'
    first = note(); first.pop('id')
    review.write_json(export/'notes/n1.json',first)
    review.import_notes(tmp_path,export)
    review.write_json(tmp_path/'batch.json',[note('n2')])
    review.import_notes(tmp_path,tmp_path/'batch.json')
    target = review.import_notes(tmp_path,export/'notes')
    assert len(json.loads(target.read_text())['notes']) == 2
    assert (tmp_path/'his-notes.md').read_text().count('artifact-note:') == 2


def test_page_title_is_short_and_escaped(tmp_path):
    review.write_page(tmp_path, 'How Git stores <files> & tracks their many changes')
    page = (tmp_path/'index.html').read_text()
    assert '<title>Review: How Git stores &lt;files&gt; &amp; tracks…</title>' in page


def test_note_changed_back_appends_latest_version(tmp_path):
    review.write_json(tmp_path/'review/timeline.json', {'current':1,'cuts':[
        {'id':1,'sentences':[sentence('s1','A sentence.',0)]}]})
    n = note()
    export = tmp_path/'export.json'
    for text in ('Remove the label.', 'Keep the label.', 'Remove the label.'):
        n['text'] = text
        review.write_json(export, [n])
        review.import_notes(tmp_path, export)
    prose = (tmp_path/'his-notes.md').read_text()
    assert prose.count('artifact-note:n1:') == 3
    latest = prose[prose.rfind('Changed note ('):]
    assert 'replaces the earlier note' in latest
    assert 'Remove the label.' in latest and 'Keep the label.' not in latest
    review.import_notes(tmp_path, export)
    assert (tmp_path/'his-notes.md').read_text() == prose


@pytest.mark.parametrize('status,field', [('done','reply'), ('declined','reason')])
@pytest.mark.parametrize('empty', [False, True])
def test_status_snapshots_skip_intermediate_and_never_go_back(tmp_path, status, field, empty):
    review.write_json(tmp_path/'review/timeline.json', {'current':1,'cuts':[
        {'id':1,'sentences':[sentence('s1','A sentence.',0)]}]})
    n = note()
    export = tmp_path/'export.json'
    review.write_json(export, [n])
    review.import_notes(tmp_path, export)
    n.update(status=status, **{field:'Explained.'})
    review.write_json(export, [n])
    target = review.import_notes(tmp_path, export)
    assert json.loads(target.read_text())['notes'][0]['status'] == status
    stale = note()
    if empty:
        stale[field] = ''
    review.write_json(export, [stale])
    review.import_notes(tmp_path, export)
    saved = json.loads(target.read_text())['notes'][0]
    assert saved['status'] == status and saved[field] == 'Explained.'


@pytest.mark.parametrize('ids', [['b', 'x', 'a'], ['a', 'x', 'b'], ['b', 'a'], ['a', 'b']])
def test_run_requires_order_and_contiguity(ids):
    rows = {key: sentence(key, text, i) for i, (key, text) in enumerate([
        ('a', 'Alpha.'), ('b', 'Beta.'), ('x', 'Unrelated.')])}
    n = note(quote='Alpha. Beta.')
    n.update(scope='run', anchor={'cut':1, 'sentence_ids':['a', 'b'], 'quote':'Alpha. Beta.'})
    cut = {'id':2, 'sentences':[rows[key] for key in ids]}
    assert review.reanchor(n, cut)['orphaned'] == (ids != ['a', 'b'])


def test_crash_then_partial_export_does_not_reverse_omitted_note(tmp_path, monkeypatch):
    review.write_json(tmp_path/'review/timeline.json', {'current':1, 'cuts':[
        {'id':1, 'sentences':[sentence('s1', 'A sentence.', 0)]}]})
    export = tmp_path/'export.json'
    n = note()
    n['text'] = 'Remove the label.'
    review.write_json(export, [n])
    target = review.import_notes(tmp_path, export)
    original = json.loads(target.read_text())['notes'][0]
    n['text'] = 'Keep the label.'
    review.write_json(export, [n])
    with monkeypatch.context() as patch:
        def crash(*args):
            raise OSError('interrupted JSON replacement')
        patch.setattr(review, 'write_json', crash)
        with pytest.raises(OSError, match='interrupted'):
            review.import_notes(tmp_path, export)
    prose = (tmp_path/'his-notes.md').read_text()
    review.write_json(export, [note('n2')])
    review.import_notes(tmp_path, export)
    saved = json.loads(target.read_text())['notes']
    assert next(n for n in saved if n['id'] == 'n1') == original
    after = (tmp_path/'his-notes.md').read_text()
    assert after.startswith(prose)
    assert 'artifact-note:n1' not in after[len(prose):]
    assert 'artifact-note:n2' in after[len(prose):]
