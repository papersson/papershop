// A chapter written with declared lifetimes: copy this to scenes/<clip>.js. Each thing on screen is
// drawn inside c.own(name, span, draw), which tags it with its owner and fades it with the span:
// in over 0.35 s from the span's start, out over 0.4 s from the first word of the sentence after
// it. So nothing outstays its sentence unless its span says so, and `studio check` names a node
// drawn outside any owner. Furniture that lives the whole chapter goes in c.ground(draw).
//
// A span is a sentence id ('03'), a range (['01', '04']: from the start of 01 to the end of 04),
// or {from, until}, each a time (c.phrase(...)) or a sentence id. draw receives the fade p, 0 to 1,
// for a movement that goes with it. `studio lifetimes VIDEO --chapter CLIP` prints what is on in
// each sentence.

export default function draw(c) {
  const { S, W, H, kit: { C } } = c
  c.ground(() => S.rect('floor', 0, H * 0.83, W, 4, { fill: C.edge }))
  c.own('{{the setting}}', ['01', '03'], () => {
    S.rect('shelf', W * 0.16, H * 0.56, W * 0.68, 12, { fill: C.edge, box: '{{the setting}}' })
    S.text('shelf:label', W / 2, H * 0.52, '{{the setting}}', { size: 52, anchor: 'middle' })
  })
  c.own('{{the subject}}', { from: c.phrase('02', '{{a phrase in sentence 2}}'), until: '02' }, p => {
    S.rect('subject', W / 2 - 60, H * 0.36 + 40 * (1 - p), 120, 180, { fill: C.warm, box: '{{the subject}}' })
  })
  c.own('{{the point}}', '03', () => S.text('point', W / 2, H * 0.26, '{{what sentence 3 says}}', { size: 44, anchor: 'middle' }))
}
