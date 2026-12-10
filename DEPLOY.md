# Deploying the demo site

The demo is a static build of the app that replays recorded analyses. It needs no backend: `src/demo/mockApi.ts` answers the app's `/api` calls in the browser.

## Build and preview

```bash
npm ci
npm run build:demo     # type-checks, then builds the demo into dist/
npm run preview        # serves dist/ locally
```

For development, run `VITE_DEMO=1 npm run dev-frontend`.

- `build:demo` uses shell syntax that works on macOS, Linux and Vercel. On Windows, run it in WSL or Git Bash.
- `build:demo` and the normal `npm run build` both write to `dist/`, and the local backend serves whatever is there. Run `npm run build` afterwards to get the normal app back.

## Environment variables

Vite reads these **at build time**, so redeploy after changing one. Their values end up in the public JavaScript. For local builds, copy `.env.example` to `.env.local`.

| Variable | Needed? | What it does |
|---|---|---|
| `VITE_DEMO` | Set by `build:demo` | `1` turns demo mode on. You don't need to add it in Vercel. |
| `VITE_WEB3FORMS_KEY` | For the request form | Access key from [web3forms.com](https://web3forms.com). Without it, "Request a demo" shows only an email link. |
| `VITE_CONTACT_EMAIL` | Recommended | Address for that email link. Without it, the link opens an email with no recipient. |
| `VITE_DEMO_MEDIA_BASE` | Optional | Where the videos are hosted if not on the site itself, for example `https://media.example.com/sets`. The app loads `<base>/<set-id>/set.mp4`. Recordings and posters always come from the site. |

## Choose where the videos live

`.gitignore` excludes `*.mp4`, so a build made from a git checkout **has no videos**. The site still builds, but clips won't play. Pick one:

1. **Build on your computer and upload the result.** The videos stay out of git. Use the CLI steps below.
2. **Host the videos elsewhere** and set `VITE_DEMO_MEDIA_BASE`. The host must support range requests, or seeking won't work.
3. **Commit the videos** with `git add -f public/demo/<set-id>/set.mp4`. They stay in the git history for good, and GitHub rejects files over 100 MB.

With options 2 and 3, Vercel can build from git.

## Deploy with the Vercel CLI

```bash
npm i -g vercel
vercel link                          # once: connect this folder to a Vercel project
vercel env add VITE_WEB3FORMS_KEY    # once; same for VITE_CONTACT_EMAIL
vercel pull --environment=production
vercel build --prod                  # runs build:demo on your computer, videos included
vercel deploy --prebuilt --prod
```

For a preview deploy, use `--environment=preview` and leave out both `--prod` flags.

Before the last step, check that the link-preview image has a full `https://` address:

```bash
grep -o '<meta property="og:image"[^>]*>' .vercel/output/static/index.html
```

If it starts with `/demo/`, build again with `VERCEL_PROJECT_PRODUCTION_URL=your-domain.com vercel build --prod`.

## Deploy from git

Import the repo in Vercel and set the production branch to `demo-site`. `vercel.json` supplies the rest. Add the environment variables in the project settings, and leave "Automatically expose System Environment Variables" on, because the link-preview image uses the production domain from it.

## What vercel.json does

- Runs `npm run build:demo` and publishes `dist/`.
- Caches `/demo/*` for one year. **Never change the files of a published set**: returning visitors would keep the old ones. Publish changes under a new set id.
- Serves the set's poster for `/api/frame/upload_<set-id>`, the thumbnail address the history list uses.
- Sends every other unknown path to `index.html`, except `/api/`, `/assets/` and `/demo/`, where a missing file stays a 404.

## Add a new set

Use only recordings you have the right to publish. The examples use the id `set-02`; ids may contain letters, digits, `-` and `_`.

1. **Encode the video and make a poster.** Do this first, so the recorded times match the published file.

   ```bash
   mkdir -p public/demo/set-02
   ffmpeg -i "my set.mov" -vf "scale=-2:480,fps=30" -c:v libx264 -preset slow -crf 26 \
     -pix_fmt yuv420p -c:a aac -b:a 128k -movflags +faststart public/demo/set-02/set.mp4
   ffmpeg -ss 30 -i public/demo/set-02/set.mp4 -frames:v 1 -q:v 3 public/demo/set-02/poster.jpg
   ```

   `+faststart` lets the video start before it has fully downloaded. Raise `-crf` for a smaller file.

2. **Record the analysis.** Start the backend with `npm run dev-backend`, then in a second terminal:

   ```bash
   npx tsx scripts/record-analysis.ts set-02 public/demo/set-02/set.mp4
   ```

   This writes `public/demo/set-02/analysis.json`. The results page shows the file name ("set") as the title. To change it, edit `title` in the top-level `result` near the end of that file.

3. **Add it to `src/demo/sets.ts`.** Use the BPM and duration (in seconds) from the recording, rounded to whole numbers.

   ```ts
   { id: 'set-02', title: 'Set title', artist: 'Artist name', bpm: 126, duration: 1800 },
   ```

   The first set in the list supplies the link-preview image.

4. **Check it.** `npm test` confirms that each set has a poster and that its BPM and duration match the recording. Then run the demo and play a clip.

5. If you use `VITE_DEMO_MEDIA_BASE`, upload `set.mp4` to `<base>/set-02/set.mp4`.
