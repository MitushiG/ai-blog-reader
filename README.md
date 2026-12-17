# Frontier Reader — Official AI Lab Blog App (Android PWA)

A lightweight, installable mobile app for Android that automatically tracks official blog posts from:
- **Google Gemini & Google DeepMind** (`blog.google/products/gemini/rss/` + `blog.google/technology/google-deepmind/rss/`)
- **OpenAI** (`openai.com/news/rss.xml`)
- **Anthropic** (`anthropic.com/news`, `/engineering`, `/research`)
- **Abundant** (`abundant.ai/blog/`)

Zero servers to pay for, zero third-party dependencies, and zero App Store headaches.

---

## Put It on Your Android Phone in 2 Minutes (Free, Updates 24/7)

1. **Create a new GitHub repo** (e.g., `ai-blog-reader`, public so GitHub Pages is free).
2. **Push this folder to GitHub:**
   ```bash
   cd ~/Desktop/ai-blog-reader
   git init -b main
   git add .
   git commit -m "Initial Frontier Reader PWA"
   git remote add origin https://github.com/<YOUR_USERNAME>/ai-blog-reader.git
   git push -u origin main
   ```
3. **Turn on GitHub Pages:**
   - Open your repo on GitHub → **Settings** → **Pages**
   - Under **Build and deployment**, set Source = **Deploy from a branch**
   - Branch = `main`, Folder = `/docs` → click **Save**
   - Within ~60 seconds your app is live at `https://<YOUR_USERNAME>.github.io/ai-blog-reader/`
4. **Enable automatic 3-hour updates:**
   - Go to the repo's **Actions** tab → click **I understand my workflows, go ahead and enable them** (if prompted).
   - GitHub Actions will now run `scripts/fetch_blogs.py` every 3 hours automatically — even while your laptop is closed.
5. **Install on your Android phone:**
   - Open `https://<YOUR_USERNAME>.github.io/ai-blog-reader/` in **Chrome on Android**.
   - Tap the **Install** button in the top bar (or Chrome's `⋮` menu → **Add to Home screen** → **Install**).
   - It now sits on your home screen with its own icon, opens full-screen, caches posts for offline reading, and tracks read/saved state locally.

---

## Run Locally on Your Mac Anytime

```bash
cd ~/Desktop/ai-blog-reader
python3 scripts/fetch_blogs.py        # Refresh posts now
python3 -m http.server 8080 -d docs   # Preview at http://localhost:8080
```
