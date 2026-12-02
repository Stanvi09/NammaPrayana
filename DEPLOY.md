# Putting NammaPrayana online

The plan: the app runs on **Google Cloud Run** in the **Mumbai region** (`asia-south1`), in the same Google project as your Firebase (`nammaprayanamain`). **Firebase Hosting** gives it a clean address (`https://nammaprayanamain.web.app`, or your own domain later).

Until launch day it stays behind the **private preview password**, so only your testers can open it.

Do these steps on your laptop, in PowerShell, from the project folder. Steps 1–3 are once only.

---

## 1. One-time setup

1. **Billing.** Firebase console → ⚙ → Usage and billing → switch to the **Blaze** plan (pay as you go). Cloud Run and phone-OTP texts both need it.
   **Set a budget alert straight away:** Google Cloud console → Billing → Budgets & alerts → e.g. ₹1,000/month, with email alerts at 50% and 90%. A small app like this normally costs very little, but the alert protects you from surprises.
2. **Install the tools**
   * Google Cloud CLI: https://cloud.google.com/sdk/docs/install (Windows installer).
   * Firebase CLI (needs Node.js from https://nodejs.org): `npm install -g firebase-tools`
3. **Log in and pick the project**
   ```powershell
   gcloud auth login
   gcloud config set project nammaprayanamain
   firebase login
   ```

## 2. Choose your two secrets

Make up two long random values. Keep them in a password manager, **never in the code or in git**.

* `NAMMA_ACCESS_PASSWORD`: the private-preview password you give testers (any user name works, e.g. `preview`).
* `NAMMA_FEED_KEY`: the key BMRCL's systems will use to send live train data later. You can skip it until then; without it the live-data feed stays off.

## 3. Deploy (and every time you update)

```powershell
gcloud run deploy nammaprayana --source . --region asia-south1 --allow-unauthenticated --max-instances 1 --memory 1Gi --set-env-vars "NAMMA_ACCESS_PASSWORD=your-preview-password"
```

The first time takes a few minutes: Google builds the container from the `Dockerfile`. At the end it prints the address, like `https://nammaprayana-xxxxx-el.a.run.app`. Open it on your phone and enter the preview password.

* `--allow-unauthenticated` means Google doesn't add its own login; the preview password guards the app instead.
* `--max-instances 1` keeps one copy of the server, so live train data (later) is the same for everyone.

To update after changes, run the same command again. Your secrets stay set.

## 4. Firebase sign-in for the hosted app

1. Paste your web app config into `web/app/firebase-config.js` (Firebase console → Project settings → Your apps → Web app). This config is not a secret; it's meant to be public.
2. Authentication → Sign-in method → **Phone** → Enable.
3. Authentication → Settings → **Authorized domains** → add the `…run.app` address from step 3 and `nammaprayanamain.web.app`.
4. Firestore → Rules → paste `firestore.rules` → Publish. *(The rules changed in Stage 2: anyone may now read station announcements.)*
5. Deploy again (step 3).

## 5. A clean address with Firebase Hosting

```powershell
firebase deploy --only hosting
```

Now the app is also at **https://nammaprayanamain.web.app**. Firebase Hosting just passes everything through to Cloud Run (see `firebase.json`).

For your own domain (e.g. `nammaprayana.in`): Firebase console → Hosting → **Add custom domain**, then follow the DNS steps. The HTTPS certificate is free and automatic.

## 6. Launch day 🚀

Remove the preview password and the app is open to everyone:

```powershell
gcloud run services update nammaprayana --region asia-south1 --remove-env-vars NAMMA_ACCESS_PASSWORD
```

Need to close it again? `--update-env-vars NAMMA_ACCESS_PASSWORD=...` puts the lock back.

## 7. When BMRCL shares live data

```powershell
gcloud run services update nammaprayana --region asia-south1 --update-env-vars NAMMA_FEED_KEY=your-long-random-key
```

Give BMRCL's team the key and the `/api/feed/*` instructions in the README. For anything long-term, store both secrets in Google **Secret Manager** instead of plain settings (`gcloud run deploy … --set-secrets`).

---

### Check before you share the link

* Phone, mobile data (not Wi-Fi): the app opens and plans a trip.
* Turn on aeroplane mode: the app still opens and plans a trip from the saved timetable.
* Open the link in a private window without the password: you see "private preview", not the app.
* `…/docs` and `…/sim` don't show anything.
