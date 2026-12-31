---
version: 2
name: Fitness
description: A training instrument for the iPhone Duo cover, open display and tabletop, with the same controls on other screens.
colors:
  paper: "#f2f4f3"
  card: "#ffffff"
  ink: "#151b1e"
  stone: "#505d62"
  forest: "#096e69"
  action: "#ff773f"
  signal: "#ff672a"
  signal-ink: "#b63a08"
  hairline: "#dce2df"
  good: "#11684d"
  warn: "#805009"
  error: "#aa2c28"
---

# Fitness

The first question is what to train today. Put the actual session name, duration,
target effort, cautions and Start together. A machined weight plate identifies a
strength plan. Leave it out when there are no lifts. Use the same graduation marks
on the readiness dial and in the live set tracker.

## Layout

- The cover shows Today, Plan, Vitals, Log and More. History, Body, Stats and
  Settings open from More. Weight, Vitals and View plan also open their matching views.
- At 640–1099 CSS pixels, keep one DOM tree and split the task and supporting
  information across two panes. Reserve at least 18px on each side of the crease
  in addition to any measured gap. Size the field grid from the exercise width.
- When the browser reports two usable segments, use their edges. Otherwise the
  Flex switch stacks two scrollable panes. Width alone cannot distinguish a bent
  display. Reset the manual choice on rotation or closing the phone. Keep edits
  and selection in place through height changes.
- For short windows move Start alongside or ahead of details. Protect the four
  safe areas. A visible keyboard takes priority over fixed navigation and footers.
- At 1100px and up the eight sections share a left navigation rail.

## Presentation

Use the system sans serif with tabular numerals, a tight bold workout title,
12–14px supporting text, 16px inputs and small monospaced exercise indices.
Group related readings with rules. Use 18px outer corners and 12px controls.
A white surface should communicate a group. Avoid a new card for every value.

Use orange with dark text for primary workout actions, graphite for ordinary
actions, and teal for charts and drill-down links. Reserve texture for the Flex
switch and the equipment illustration. Keep visible focus, control names,
44px targets and reduced motion. Status always includes words.

## Trust and interaction

- Readiness is an estimate out of 100. Confidence uses the supplied category.
  Missing readings have no progress fill. Older activity shows the observation
  date. Keep the sync check separate from the dates of measurements and identify
  any additional source that constrained the plan.
- Paint available sections as they resolve. A failed plan gets Retry. Only a
  confirmed empty schedule can say Rest day.
- Targets and logged RPE are different. Set progress counts check marks. The
  submission preview counts what Complete will actually send, including
  unchecked prefills when an exercise has no checked sets.
- During sync review, only one copy of the workout is editable. Returning a
  queued workout to the editor restores draft saving. A successful retry
  retires the matching form. Keep the editor open on a failed local write.
- The Today sleep chart uses the store's seven calendar dates. A missing
  night leaves a gap. Taps, drags and arrow keys read the exact selected
  night. Keep data quality warnings and the sample size above the plot.
- A check updates the count and the bar for that exercise. Indicate the next
  unchecked set separately. Move the editor only for deliberate navigation
  or to keep the last edited field in view after a fold. Respect manual scrolling.
- Show the small check plate once for a fully checked, newly confirmed session.
  Use a star only for a verified increase in the same machine's estimated
  one-rep max, with the old and new estimates in pounds. Leave comparisons out
  when prior results, exercise names or local sync state are ambiguous.
- Partial saves, unchecked prefills and retries get plain confirmations. A clock
  means the workout is on this device and awaiting sync. Use static feedback
  with reduced motion. Keep Done available immediately in every case.

## Regression checks

Use synthetic accounts. Run the repository checks in AGENTS.md. The FIT-306
browser session runs tests/duo_layout.js against the production page before the
workout-state matrix. Compare the cover at 466×678, both 951×669 and 669×951
open layouts, a shortened window, a small phone and desktop. Check real control
hit targets, rotation during editing, error recovery and the resulting History row.
