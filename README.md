# Europe Snow Map

A zoomable map of current snow depth across Europe, built as a single static page (`index.html`).

- **Data:** [Open-Meteo DWD ICON API](https://open-meteo.com/en/docs/dwd-api) (`current=snow_depth,temperature_2m`). Over Europe this is ICON-EU at about 7 km resolution. No API key needed.
- **Map:** [Leaflet](https://leafletjs.com/) with the free Esri Light Gray Canvas basemap (no key needed). Place labels are drawn on top of the snow layer.

## How it works

- The page samples a grid of points across the current view and fetches them in batches of 100 locations per request.
- The grid gets finer as you zoom in: about 2.5° for all of Europe, down to 0.0625° (roughly the ICON-EU grid) when zoomed in close.
- Values are bilinearly interpolated into a Web-Mercator image overlay. The colour bands run from 1 cm to more than 2 m.
- Click anywhere on the map for that exact point's snow depth, temperature and model elevation.
- Readings are cached in `localStorage` for the current hour, so panning back or reloading doesn't refetch data.

## Free API limits

Open-Meteo's free tier allows about 600 locations per minute and 10,000 per day. To stay within that, each view is capped at 500 points. If you pan and zoom a lot, you may briefly see a rate-limit message. Wait a minute and it will resume.

## Run

Open `index.html` in a browser, or serve the folder:

```sh
python3 -m http.server 8000
```

You can also host it on GitHub Pages.

## Facial expression scanner

`expressions.html` is a separate page that reads facial expressions from your camera or a photo: smiling, surprised, frowning, scowling, puckering, winking, eyes closed or neutral. It handles up to four faces at once.

- It uses Google's [MediaPipe Face Landmarker](https://ai.google.dev/edge/mediapipe/solutions/vision/face_landmarker), which runs in the browser. Images are never uploaded, and the page's content security policy blocks MediaPipe's usage metrics.
- The library and model are downloaded on load, so the page needs an internet connection.
- The camera only works over `https://` or on `localhost`. With the server above running, open <http://localhost:8000/expressions.html>.
- To tune an expression, edit `EXPRESSIONS` and `THRESHOLD` in the script. The scores are hand-tuned rules, not a trained emotion classifier.
