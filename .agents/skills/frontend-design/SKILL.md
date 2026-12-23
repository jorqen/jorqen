---
name: frontend-design
description: Choose a visual direction for new UI or a requested redesign.
license: Complete terms in LICENSE.txt
---

# Frontend Design

Ground the direction in the brief's subject, audience, real content and the page's job.
For this resume, content and export contracts remain in [the project guide](../../../AGENTS.md).
Follow an explicit visual brief; preserve the existing design system when the task is a focused change.

## Direction

- Choose a palette, typography and layout that express the subject. Do not select a familiar
  cream/serif, dark/neon or newspaper treatment solely because it is a convenient default.
- Give the hero a clear thesis: use the headline, image or interaction that best conveys the subject.
- Pair display and body typography deliberately, with a coherent type scale and clear roles.
- Use numbering, dividers and labels only when they encode real structure; numbered steps need a sequence.
- Give the page one memorable element and keep supporting elements restrained.
- Use motion when it helps meaning or interaction; omit effects that compete with the content.

## Build and inspect

Before a substantial redesign, sketch the palette, type roles, layout and distinctive element.
Compare that direction with the brief and revise choices that could belong to an unrelated site.
Use those decisions consistently while building; keep CSS specificity predictable so selectors
such as `.section` and element selectors do not accidentally override spacing.

Inspect the rendered result at wide and narrow widths, including keyboard focus and reduced motion.
Remove decoration that does not help the page's job. Match implementation detail to the direction:
minimal layouts still need precise spacing, typography and alignment.

For UI copy, use [better-writing](../better-writing/SKILL.md); domain-specific implementation
and review guidance is in the other project UI skills, without duplicating their rules here.
