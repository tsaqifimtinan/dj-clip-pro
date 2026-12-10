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
| `VITE_DEMO_MEDIA_BASE` | Optional | Where the videos are hosted if not on the site itself, for example `https://media.example.com/sets`. The app loads `<base>/<set-id>/set.mp4?v=2`. Recordings and posters always come from the site. |

## Choose where the videos live

`.gitignore` ignores `*.mp4` everywhere except `public/demo/**/set.mp4`, so each set's video can be committed and other `.mp4` files stay out of git. This repo uses option 1:

1. **Commit the videos** with `git add public/demo/<set-id>/set.mp4`. They stay in the git history for good. GitHub rejects files over 100 MB, so keep each one under 90 MB.
2. **Host the videos elsewhere** and set `VITE_DEMO_MEDIA_BASE`, for example on [Cloudflare R2](#host-the-videos-on-cloudflare-r2). The host must support range requests, or seeking won't work.
3. **Build on your computer and upload the result** with the CLI steps below. This works whether or not the videos are in git.

With options 1 and 2, Vercel can build from git. With options 2 and 3, don't commit new videos: `git add -A` picks them up.

## Host the videos on Cloudflare R2

Only `set.mp4` goes to R2. `analysis.json` and `poster.jpg` stay in `public/demo/`. The examples use a bucket named `dj-clip-demo`.

1. **Create the bucket.** In the Cloudflare dashboard, open R2 and select **Create bucket**, or run:

   ```bash
   npx wrangler login
   npx wrangler r2 bucket create dj-clip-demo
   ```

2. **Make it public.** In the bucket's **Settings**, either add a domain under **Custom Domains** (it must be managed by Cloudflare) or enable the **Public Development URL** (`https://pub-….r2.dev`). Cloudflare rate-limits the `r2.dev` address and doesn't cache it, so use a custom domain for a site you share widely.

3. **Add a CORS rule.** In **Settings > CORS Policy**, paste this with your own Vercel domain. An origin has no path and no trailing slash.

   ```json
   [
     {
       "AllowedOrigins": ["https://your-project.vercel.app"],
       "AllowedMethods": ["GET", "HEAD"],
       "AllowedHeaders": ["Range"],
       "ExposeHeaders": ["Accept-Ranges", "Content-Length", "Content-Range"],
       "MaxAgeSeconds": 3600
     }
   ]
   ```

   Preview deployments have their own addresses. Add those too if you need them.

4. **Upload the video** as `<set-id>/set.mp4`, using one of these. Wrangler accepts files up to 315 MB, and without `--remote` it only writes to local test storage.

   ```bash
   npx wrangler r2 object put dj-clip-demo/set-01/set.mp4 --remote \
     --file public/demo/set-01/set.mp4 --content-type video/mp4 \
     --cache-control "public, max-age=31536000, immutable"
   ```

   With [rclone](https://developers.cloudflare.com/r2/examples/rclone/), once you have a remote named `r2`:

   ```bash
   rclone copyto public/demo/set-01/set.mp4 r2:dj-clip-demo/set-01/set.mp4 \
     --header-upload "Cache-Control: public, max-age=31536000, immutable"
   ```

   Browsers keep the file for a year, so never replace it. Publish a changed video under a new set id.

5. **Check it.** Expect `206`, `content-type: video/mp4`, `content-range`, the `cache-control` above and `access-control-allow-origin`:

   ```bash
   curl -s -o /dev/null -D - -H "Range: bytes=0-1023" -H "Origin: https://your-project.vercel.app" \
     https://media.example.com/set-01/set.mp4
   ```

6. **Point the site at it.** In Vercel, set `VITE_DEMO_MEDIA_BASE` to the public address, including `https://` and without the set id (for example `https://media.example.com`), for Production and for Preview if you use it. Then redeploy, because the value is read at build time.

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
- Caches `/demo/*` for one year. **Never change the files of a published set**: returning visitors would keep the old ones. Publish changes under a new set id. A missing file's 404 is cached the same way, which is why the video URL in `src/demo/demoState.ts` ends in `?v=2`.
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

5. If you use `VITE_DEMO_MEDIA_BASE`, upload `set.mp4` to `<base>/set-02/set.mp4` (for R2, see [the upload step](#host-the-videos-on-cloudflare-r2)).
