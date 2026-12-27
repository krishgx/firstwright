# Native mobile apps

Read this when `frame.md` names iPhone or Android as the platform. It changes the other guides where they differ.
A website or web app used on a phone is not a native app: it follows the normal rules.

## Choose the platform

- One platform leads all rounds: the one most of the audience uses, or the one the project already builds for.
  If the files do not say, that is one of the three questions for the user.
- With both platforms, the other one follows in the Finish step, as its own version of the main screen.
  One screen that mixes both systems feels wrong on each.
- Note how the app is built (SwiftUI, Compose, React Native, Flutter), because that decides which system parts it gets for free.

## Research

- At least one of the 6 to 8 candidates is the platform's own guidance, shown with a picture of the part that matters here:
  Apple, developer.apple.com/design/human-interface-guidelines, or Material, m3.material.io.
  It is there for how things work. The user still picks the look from the real apps.
- The other candidates are real apps, seen on their store page, in a mobile gallery or on their own site.
  Store pictures are often posters with a slogan: note the app's screen, not the poster around it.
- Save the screenshots at phone size. A wide screenshot is not needed.
- Read the platform's current page before building. Both systems change every year, and what you remember may be old.

## What each direction shows

| File | Screen |
|---|---|
| `home.html` | the home screen, as a person sees it on an ordinary day, with their things in it |
| `inner.html` | the one inner screen that matters most: a detail, a form or a step of the main task |
| `parts.html` | the UI kit, on one sheet as wide as the phone |

- A home screen is not a landing page. No slogan, no button that sells, no picture that only decorates.
- The main visual is the content itself or the way it is shown: a photo, a chart, a map, a big number, a drawn object.
- The first tap of the main task is in reach of the thumb.

## Platform rules

| | iPhone | Android |
|---|---|---|
| Design size | 402 x 874 | 412 x 915 |
| Keep clear | about 62 at the top and 34 at the bottom | about 48 at the top and 24 at the bottom, different on each phone |
| Touch target | at least 44 x 44 | at least 48 x 48, with 8 between |
| Text | 17 for reading, never under 11 | 16 for reading, never under 12 |
| System lettering | San Francisco, through `-apple-system` | Roboto, from Google Fonts |
| Main sections | tab bar that floats above the content, few tabs, one-word labels | navigation bar over the full width, 3 to 5 places, icon with label |
| Main action | in the content or the toolbar, never in the tab bar | may be a floating button above the navigation bar |
| Going back | button at the top left, and a swipe from the left edge | the system's back gesture from either edge, and an arrow in the top bar |

- Background and scrolling content run behind the system bars. Text and buttons stay clear of them.
- Draw the system bars small and quiet: the time, signal and battery at the top, the gesture line at the bottom.
- Sheets, alerts, switches, date pickers and the keyboard work and sit the way the platform does it.
- Never copy Apple's fonts or symbols into the files. Use a similar free icon set, and write the system symbol's name in the kit.

**Where the character comes from.** People know the system parts already, so a strange tab bar costs more than it gives.
Put the direction's character into content, lettering, colour, illustration, cards, empty states and the one signature component.
The three directions still differ in layout, lettering, colour and kind of main visual. Three colour themes of one stock app are not three directions.

## Build and show

- Each screen is one box of the design size, centred on a plain page, that scrolls inside itself.
  Bars are pinned inside the box, not to the window, so the page also looks right when it is opened full size.
- In the review page, set `"sizes"` to `["iphone"]` or `["android"]`. It then shows the screens at that size, with no desktop width.
- There is no pointer, so no hover. The kit shows normal, pressed, selected and disabled, and focus for people who use a keyboard.
- These are pictures of an app, made with HTML. Tell the user so: real scrolling, haptics and system effects come only with the built app.

## Check

Use the design size in place of 1280 and 375 px. Add these to "Does it work?":

1. Nothing sits under the camera area, the bars or the gesture line, and a panel hides no label.
   The time and the gesture line stay readable on whatever scrolls behind them.
2. With text enlarged by a third, nothing is cut off and the main action can still be reached.
3. Every touch target has the platform's size.
4. Someone who uses this platform every day would find back, search and the main sections without looking for them.

## Finish and lock

- Add the dark version of the main screen, because both systems have a dark setting.
- With both platforms: add the second version as `home-android.html` or `home-iphone.html`, name it in `labels`, and list both in `"sizes"`, the leading one first: `["iphone", "android"]`.
  The page then picks the right phone for each screen.
  Colour, lettering, tone and the signature component stay. Bars, back, sheets and the system lettering change.
- In `DESIGN.md`, Layout holds the design size, the areas to keep clear and what happens on a small phone and with large text.
  The base library is the platform's own components, and each part names the one it is built from.
- Where the platforms differ, the part file has one line for each. Compare finished screens on a simulator or a phone.
