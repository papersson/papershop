"""Prepare independent chapter jobs from the story the user has locked."""
import json
import shlex
from pathlib import Path

from . import agent_hook, chapter, narration, script, settings, world, timeline as tl
from .env import ROOT


def kodawari_bible(video):
    """The bible of a film that opted in to kodawari (references/kodawari.md), else None. An opted-in
    film without one cannot shoot: its chapters would fall back to the generic look."""
    from . import kinds
    if not kinds.needs(video, 'bible'):
        return None
    path = Path(video) / 'research' / 'kodawari' / 'bible.md'
    if not path.is_file() or not path.read_text().strip():
        raise SystemExit(f'{video} opted in to kodawari (or is a polished film) but has no research/kodawari/bible.md. Write the bible '
                         f'({ROOT / "references/kodawari.md"}) and show its proof frame to the director before the shoot.')
    return path.read_text().strip()


def prepare(video):
    video = Path(video).resolve()
    brief = video / 'research' / 'brief.md'
    if not brief.is_file():
        raise SystemExit(f'Write the agreed story to {brief} before preparing the shoot.')
    from . import kinds
    if kinds.needs(video, 'panel') and not list((video / 'research' / 'reviews').glob('panel-*.md')):
        raise SystemExit(f'Run `studio panel {video}` and bring its findings to the user before the story locks; '
                         'the shoot starts from a story the panel has read.')
    bible = kodawari_bible(video)
    narration.narrate(video)
    timeline = tl.build(video)
    chapters = {c.id: c for c in script.read(video)}
    sections = script.sections((video / 'SCRIPT.md').read_text())
    beats = sections.get('Beats', 'The screen notes below describe this chapter’s beats.')
    out = video / 'research' / 'shoot'
    out.mkdir(parents=True, exist_ok=True)
    active = agent_hook.activate(video, timeline['tracks']['scene'])
    jobs = []
    from . import patterns
    proven = patterns.listed()
    style_path = video / 'research' / 'style-frames' / 'manifest.json'
    style = json.loads(style_path.read_text()) if style_path.exists() else {}
    sound_path = video / 'research' / 'sound.json'
    sound = json.loads(sound_path.read_text()) if sound_path.exists() else {}
    for c in timeline['tracks']['scene']:
        cid = chapter.validate(video, c['id'])
        (video / 'data' / cid).mkdir(parents=True, exist_ok=True)
        (video / 'cues').mkdir(exist_ok=True)
        cues = video / 'cues' / f'{cid}.json'
        if not cues.exists():
            cues.write_text('{}\n')
        scene = f"scenes/{cid}.js"
        commands = [f'studio check {shlex.quote(str(video))} --chapter {cid}',
                    f'studio attention {shlex.quote(str(video))} --chapter {cid} --where',
                    f'studio run {shlex.quote(str(video))} data/{cid}/build.py']
        identity = active['lanes'][cid]
        lines = [f'# Shoot {cid}: {c["title"]}', '',
                 f'Claude Agent description: `{identity["tag"]} Build chapter {cid}`.',
                 f'Launch in the background. Your first tool call must be Read on `{identity["job"]}`. The tagged launch result or this Read joins your subagent id to the lane; subsequent scoped tool activity and stop are automatic.', '',
                 f'This chapter occupies {c["start"]:.3f}–{c["end"]:.3f} seconds on the shared timeline.', '',
                 '## Locked story', '', brief.read_text().strip(), '',
                 '## Chapter narration', '', '| Sentence | Start | End | Words | Breath |', '|---|---:|---:|---|---|']
        for s in timeline['tracks']['narration']:
            if s['clip'] == cid:
                words = s.get('caption', s['text']).replace('|', '\\|')
                pause = s.get("pause", {})
                breath = f'{pause["start"]:.3f}–{pause["end"]:.3f} s: still and silent' if pause.get("breath") else "—"
                lines.append(f'| {s["id"]} | {s["start"]:.3f} | {s["end"]:.3f} | {words} | {breath} |')
        own_beats = '\n'.join(line for line in beats.splitlines() if not line.startswith('|') or line.startswith('| Chapter') or line.startswith('|---') or line.split('|')[1].strip() == cid)
        lines += ['', '## Beats and hero moments', '', own_beats, '', '### Chapter screen notes', '']
        lines += [f'- {n.start}–{n.end}: {n.text}' for n in chapters[cid].screen]
        craft = video / 'research' / 'story' / f'{cid}.md'
        if craft.is_file():
            lines += ['', '## Chapter craft', '', craft.read_text().strip()]
        frames = [f for f in style.get('frames', []) if f['clip'] == cid]
        lines += ['', '## Style frames', '']
        if frames:
            lines += [f'Look decision: {style.get("judgment", "See manifest")}; accepted by {style.get("accepted_by", "not recorded")}.',
                      f'Reference: {style.get("reference", "See manifest")}.',
                      'Inspect these final-quality images. Match their drawing style, typography, palette, camera and scale. Abstract subjects use 2D craft in the style taste.md sets (windows only for a programmer at work, pictures as plain as the subject); physical subjects may use materials and light only after the hard 3D admission test in taste.md. Vary close-ups, overviews, comparisons and layouts:']
            lines += [f'- {f["role"]}, local {f["t"]} s: {video / f["file"]}' for f in frames]
        else:
            lines += ['No style frame recorded for this chapter. Report the missing look target to the main session.']
        if proven:
            lines += ['', '## Proven beats', '', f'Beats that won a blind comparison in earlier films (STUDIO_HOME/patterns/, `studio pattern list`); read one when its reason fits a moment here:',
                      *[f'- {n}: {r}' for n, r in proven]]
        cast = world.meanings(video)
        if cast:
            lines += ['', '## The cast', '', 'Draw each member only through its module, and only for what it stands for:', *cast]
        if (video / 'data' / 'world.json').exists():
            lines += ['', '## The example', '', 'Read the example from data/world.json (kit.md); never retype its items. `studio world VIDEO` walks it through every chapter.']
        if bible:
            lines += ['', '## Kodawari bible', '',
                      'This film opted in to kodawari. The bible below is binding: its spine, palette, line, motion, cast, world and never-list override defaults. Report anything it does not cover to the main session.', '',
                      bible]
        lines += ['', '## Permitted sound events', '',
                  'Only these tactile touches may have sound. Abstract operations, labels and reveals stay silent.',
                  json.dumps(sound.get(cid, []), ensure_ascii=False, indent=2),
                  'An empty list means no effects. Propose any change to the main session; do not add accents yourself.']
        lines += ['', '## Your workspace', '',
                  f'Read {ROOT / "references/taste.md"} and {ROOT / "references/kit.md"}.', '',
                  f'Write only {scene}, cues/{cid}.json and data/{cid}/. Use absolute timeline seconds or narration anchors in your cues. Prefix cue names with {cid}-.',
                  'Treat every shared file as read-only. Report any needed change to the main session. Put proposed sound and typing plans in your data folder for the main session to apply.',
                  'Keep the agreed voice, story and timing. Match the style frames and perform the hero moment. Keep marked breaths still and silent; reset between sections. Let related motion flow under narration elsewhere, with one genuinely new mechanism at a time. Avoid unrelated simultaneous activity and unmarked dead time.', '',
                  f'Codex (or sessions without hooks): emit `studio event {shlex.quote(str(video))} agent.activity "plain-language action" --lane {cid}` on meaningful actions; never send fake heartbeats. Claude reports scoped tool activity automatically. Legacy Task payloads without tool-event agent ids can use explicit events for generic commands/shared-file reads; only owned paths and Studio VIDEO+CLIP commands are automatically attributable there.',
                  f'Run `studio wait {shlex.quote(str(video))} --chapter {cid} --timeout 1` between actions. It returns queued notes even after a restart. Acknowledge each with `studio notes VIDEO --start ID`, act, then `--resolve ID --reply "what changed"`. Honour control notes immediately: stop this lane (or the whole build when addressed to all), emit agent.stopped and return.',
                  f'Pin a judgment call with `studio event VIDEO decision "reason" --lane {cid} --t SECONDS`. Before you report back, watch the chapter once, muted, at full speed: `studio watch VIDEO --chapter {cid}`, then `--note FILE` with what you saw. End with `studio done VIDEO --chapter {cid}`: it refuses while a limit is open, a look is neither fixed nor answered (`studio intended`), or the watch is for an earlier version.', '',
                  'Run these commands from the main session’s environment:', '', '```sh', *commands, '```', '',
                  f'The check writes frames to .cache/chapters/{cid}/. Inspect them. Return the changed paths, the check result and any shared changes needed.', '']
        path = Path(identity['job'])
        path.parent.mkdir(parents=True, exist_ok=True)
        text = '\n'.join(lines)
        path.write_text(text)
        (out / f'{cid}.md').write_text(text)  # convenient latest job; the unique path binds hooks
        jobs.append({'chapter': cid, 'brief': str(path), 'description': f'{identity["tag"]} Build chapter {cid}',
                     'prompt': f'Your first tool call must be Read on {path}. Build chapter {cid}, following its workspace boundary. Check and inspect your frames, then report back.'})
    return jobs


def main(args):
    jobs = prepare(args.video)
    print('Use the main session’s Agent tool to start these jobs together, one agent per chapter:')
    for job in jobs:
        print(f'\nAgent description: {job["description"]}\nrun_in_background: true\n{job["chapter"]}: {job["prompt"]}')
    print('\nWhen every chapter has landed, apply the reported shared changes, rebuild the timeline and make one cut:')
    v = shlex.quote(str(args.video))
    print(f'studio timeline {v}\nstudio cut {v}\nstudio desk {v}')
    return 0
