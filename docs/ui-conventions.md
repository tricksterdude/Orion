# Dashboard UI conventions

These are established rules for StreamGaffer's dashboard pages (Setup,
Settings, Operations, Home, Diagnostics, Service, Cinema Checkup), settled
live with Richard across several rounds of feedback on 24-25 September 2026.
Apply them to any new section or page added from now on, not just the ones
already fixed - Richard asked for this explicitly rather than having each
page reinvent its own layout.

## Section titles are 21px

Every page's section/panel title (an `<h2>`, or a `<strong>`/heading used the
same way) is **21px**, matching Setup's "Current setup" summary heading. Do
not give a new section its own larger or smaller size "because it looks
nicer" - that drift is exactly what caused the inconsistency this rule fixes
(sizes had spread from 20px to 34px across different pages before this).

**One documented exception:** Diagnostics uses a deliberately large, bold
"hero" visual style throughout the whole page (its headline, its
overall-status number, and its own section titles are all large). Forcing
just its section titles down to 21px made it look broken next to the rest of
that page's own typography - confirmed live. If a future page is designed
around that same big/bold aesthetic rather than the dense, functional style
the other pages use, its section titles can stay proportionate to its own
hero elements instead of matching the 21px rule. This is a judgement call,
not a loophole - default to 21px unless the page is genuinely hero-styled
throughout.

## Every section is collapsible

Wrap each page section in `<details class="panel">` /
`<summary class="panel-header">` instead of `<section class="panel">` /
`<header class="panel-header">`. This is the same `.panel` class either way,
so no other CSS changes - `<details>`/`<summary>` are just drop-in
replacements for `<section>`/`<header>`.

Default to **closed**, except for something that's genuinely a useful
at-a-glance summary on its own (Setup's "Current setup" is the only current
example) - most sections default closed.

### The `::before` marker gotcha

If a `summary.panel-header` has more than one direct child (e.g. a title
`<div>` and a status `<span>` off to the side, laid out with
`justify-content: space-between`), do **not** put the disclosure triangle's
`::before` directly on `summary.panel-header` itself. It becomes a third
flex child and breaks the two-item `space-between` layout, pushing the title
toward the middle instead of the left edge - this broke Setup's own "Current
setup" header the first time and had to be fixed. Put the marker on the
`<h2>` inside instead (`summary.panel-header h2::before`), so the flex
container still only has its original children.

```css
summary.panel-header {
    cursor: pointer;
    list-style: none;
}
summary.panel-header::-webkit-details-marker { display: none; }

summary.panel-header h2::before {
    content: "▶";
    display: inline-block;
    margin-right: 12px;
    color: var(--cyan);
    font-size: 16px;
    vertical-align: middle;
}
details[open] > summary.panel-header h2::before { content: "▼"; }
```

If a summary only ever has one child (just a title, no status badge), the
marker can go directly on `summary.panel-header` instead - no flex-splitting
risk there.

## Related action buttons sit in one row

When a section has more than one button that does something to the same
thing (Save/Replace, Remove, Delete), all of them go in a single
`<div class="actions">` row together - the same pattern Settings' "System
profile" section already used for "Review setup" / "Export safe profile" /
"Run first-time walkthrough again". Don't let "Save" sit alone in its own
row with "Remove"/"Delete" stacked below it in a separate row - that was the
inconsistency Richard flagged and asked to be fixed everywhere.

Buttons that submit different data to different routes still need to stay
inside their own `<form>` - but the button itself doesn't have to be a
descendant of that form. Use HTML5's `form="<id>"` attribute on the button
to submit a specific form from anywhere else in the page, and put the
buttons together visually instead:

```html
<form id="jellyfin-save-form" method="post" action="...">
    <input type="hidden" name="token" value="...">
    <label>...</label>
    <input ...>
</form>

<form id="jellyfin-remove-form" method="post" action="..." onsubmit="return confirm('...');">
    <input type="hidden" name="token" value="...">
    <input type="hidden" name="action" value="remove">
</form>

<div class="actions">
    <button type="submit" form="jellyfin-save-form">Replace securely</button>
    <button type="submit" form="jellyfin-remove-form">Remove saved key</button>
</div>
```

`onsubmit="return confirm(...)"` on the form still fires correctly even when
the submitting button lives outside it via `form=` - confirmed live, no
special handling needed for confirmation dialogs.

## Names always start with a capital letter

Any name shown as a section/card/page label (a configured service, a
discovered Docker candidate, a container update, a service detail page's own
`<h1>` and `<title>`) must start with a capital letter, regardless of how it
was actually stored - Docker container names are routinely all-lowercase,
and that read as a mistake once several sections were sitting side by side,
then again on the service detail page's own giant headline. This has to be
a **display-time** rule, not just a fix at the point something gets added -
a name fixed only at discovery time can't help something added before the
fix existed, and it has to be applied on *every* page that shows a name, not
just the one it was first noticed on.

Use the shared `capitalised_name` Jinja filter (registered once in
`app/api/server.py`, available in every template) rather than a per-template
macro or a one-off string replacement - a macro only defined in one
`.html` file doesn't help the next page that also shows a name:

```python
def _capitalised_name(value):
    text = str(value or "")
    return (text[:1].upper() + text[1:]) if text else text

# in OrionAPIServer.__init__:
self.app.jinja_env.filters["capitalised_name"] = _capitalised_name
```

```jinja
{{ service.name|capitalised_name }}
```

Where the exact known branding matters more than just "starts with a
capital" (e.g. "AIOStreams", not "Aiostreams"), also maintain a small
known-name map at the point a name is first suggested (see
`ContainerServiceDiscovery.KNOWN_DISPLAY_NAMES` in
`app/api/service_discovery.py`) - but the blanket `capitalised_name` filter
is what guarantees every name meets the baseline everywhere, including names
nobody has special-cased, and on pages nobody's added a known-name map to.

## Numbers stay glued to their unit

A value and its unit (`200 ms`, `19.9 ms`, `HTTP 200 · 12.5 ms`) must never
wrap across a line break with the unit stranded on its own line. Join the
whole phrase with `&nbsp;` (a literal HTML entity in the template source,
not a Python/Jinja string) rather than a normal space, e.g.
`{{ value }}&nbsp;ms`, or the whole multi-part phrase at once:
`·&nbsp;HTTP&nbsp;{{ status }}&nbsp;·&nbsp;{{ value }}&nbsp;ms`.

Tests that assert on this text need to match the literal `&nbsp;` in the raw
HTML source (`assert "HTTP&nbsp;200&nbsp;·&nbsp;12.5&nbsp;ms" in page`), not
a Unicode non-breaking-space character - the raw HTML response text still
contains the entity as literal characters, not the rendered glyph a browser
would show.

## `[hidden]` needs a specific enough selector

If an element also has its own explicit `display` set by a class (e.g.
`.pill { display: inline-flex; ... }`), that author rule silently beats the
browser's default `[hidden] { display: none }` styling at equal
specificity - the element stays visible even with the `hidden` attribute
set. This is not theoretical: it happened to the Operations
"Template update available" badge and meant it could show regardless of
whether an update was actually available, confirmed by toggling `hidden`
directly and reading the computed `display` value. Any element that both
carries a component class with its own `display` *and* needs to be
JS-toggled via the `hidden` attribute needs an explicit override:

```css
.some-badge[hidden] { display: none; }
```
