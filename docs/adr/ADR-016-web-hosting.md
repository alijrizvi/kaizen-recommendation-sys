# ADR-016 · Web hosting: Azure Container Apps during the trial, a free host after it

- **Status:** Accepted as a decision (owner, 2026-12-31). **Not launched:** going live is a separate,
  owner-approved step.
- **Context:** ADR-015 left hosting to slice 6.7. The app is one process: `create_site` serves the
  built React files and the API from one address. The owner wants $0 and no surprise bill.
- **Decision:** Azure Container Apps (Consumption, scale to zero, at most 1 replica) while the free
  trial runs, until about 2027-01-23. Real Gold data, the registry and Key Vault are already there.
- **Owner's condition:** only if Azure switches itself off when the trial ends. It does as long as the
  account is never upgraded: the spending limit blocks charges, and the subscription is disabled when
  the credit or the 30 days run out. **Never upgrade to pay-as-you-go or remove the spending limit.**
- **After the trial:** move to a free host used by independent developers. First candidate: **Render**
  (free Docker web service, 512 MB RAM, sleeps after 15 idle minutes, no permanent disk).
- **Why not:** Hugging Face Docker Spaces (its docs now ask for a paid plan); an always-on server
  (costs money while nobody visits).
- **Before launch (all required):**
  1. Run the app on real Gold picks; so far it has only run on made-up data.
  2. Check in the Azure portal that the spending limit is on.
  3. Keep the INV-18 spend ledger outside the container. Both hosts wipe the local disk when they
     sleep, which would reset the daily cap. Until that exists, launch **without** the owner's OpenAI
     key: visitors then use their own.
  4. Re-check the dataset's terms for a public demo (`docs/LEGAL.md`).
  5. Measure memory with review search on. The rest peaks near 240 MB with 1.5M reviews; the
     search models are not measured yet and may not fit in 512 MB.
- **Checked 2026-12-31:** azure.microsoft.com (free account, free services), render.com/docs,
  huggingface.co/docs/hub/spaces-overview. Re-check before launch.
- **Amendment (owner, 2026-12-31): a permanent public demo on GitHub Pages.** `npm run build:demo` builds
  the web app with the made-up demo's API answers saved as files, and `.github/workflows/pages.yml`
  publishes it. It has no server, real data, AI calls or key field, so it costs nothing and can't spend
  credits. The launch checklist above still applies to the full app.
