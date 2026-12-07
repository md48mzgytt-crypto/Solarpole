# Putting SolarPole online (GitHub + Render)

About 30–45 minutes, once. After that, every approved change goes online by itself.

## What you will end up with

| Piece | Where | Cost |
| --- | --- | --- |
| Code | Private GitHub repository | Free |
| Live program, used on the iPad | Render web service `solarpole`, Frankfurt | $7/month |
| Database (all the records) | Render Postgres `solarpole-db`, Frankfurt, restore to any moment of the last 3 days | $6/month + about $0.30/GB |
| Test copy, demo data only | Render web service `solarpole-test`, free plan (sleeps when unused, ~1 min to wake up) | Free |
| Automatic tests on every change | GitHub Actions | Free |

Prices were checked in December 2026 on render.com/pricing. Confirm them before you commit the client to a budget.

**Who owns the accounts?** Create the GitHub and Render accounts in the **client's name**, with the client's email and payment card, and add yourself as a collaborator.
That way the client owns the code and the data, and the setup doesn't depend on you personally.

---

## 1. GitHub: put the code online (private)

1. Create a GitHub account for the client at github.com, or use an existing one.
2. Create a **new private repository**, e.g. `solarpole`. Leave it empty: no README, no .gitignore.
3. From the `solarpole` folder on your PC (it is already a Git repository, with the `main` and `test` branches):
   ```bash
   git remote add origin https://github.com/<account>/solarpole.git
   git push -u origin main
   git push -u origin test
   ```
4. On GitHub, open the **Actions** tab. The *Tests* workflow runs and should finish green in about 2 minutes.
5. Recommended, under Settings → Branches → Add rule for `main`: tick "Require a pull request before merging" and
   "Require status checks to pass" → choose **tests**. Nothing then reaches the live program without passing the tests.
6. Add yourself as a collaborator (Settings → Collaborators) so you can review the client's changes.

## 2. Render: create the program, the database and the test copy

1. Create a Render account at render.com, using **Sign up with GitHub** with the client's GitHub account. Add the payment card (Billing).
2. **New → Blueprint** → choose the `solarpole` repository. Render reads `render.yaml` and lists three things to create:
   `solarpole`, `solarpole-test` and the `solarpole-db` database.
3. Render asks for two values:
   - `SOLARPOLE_ADMIN_USER`: the first administrator's username, e.g. `direction`
   - `SOLARPOLE_ADMIN_PASSWORD`: a strong password, **at least 10 characters**, not a common word
4. Click **Apply**. The first build takes 5–10 minutes.
5. When `solarpole` shows **Live**, open its address (`https://solarpole-xxxx.onrender.com`). Log in with the administrator from step 3.
6. Afterwards you can remove `SOLARPOLE_ADMIN_PASSWORD` from the environment variables. It is only used once, to create the first account.

## 3. First settings (in the program)

1. **Paramètres société**: company name, address, NIU, RCCM, logo.
2. **Paramètres de coûts**: hourly rates per workstation and the overhead rule.
3. **Utilisateurs**: one account per person, with a role and a language. Operators can't change prices or settings.
4. Then enter the real data: items, opening stock, suppliers, pole models and drawings, bills of materials.

## 4. The iPad

On the iPad, open the address in **Safari** → Share button → **Sur l'écran d'accueil**. SolarPole then opens full-screen, like an app.

## 5. Optional: the client's own web address

To use something like `gestion.entreprise.cm` instead of `onrender.com`:
1. In Render: `solarpole` → Settings → Custom Domains → add the domain. Render shows a DNS record to create.
2. Create that record with the domain registrar.
3. In Render → `solarpole` → Environment: set `ALLOWED_HOSTS` = `gestion.entreprise.cm`. Render then redeploys.

## 6. Moving data that was entered on the Windows PC version

Only needed if real data was already typed into the PC version.

1. On the PC version: Paramètres société → **Télécharger** (full backup). You get a `.json` file.
2. In Render: `solarpole-db` → Connect → copy the **External Database URL**.
3. On the PC, in the `solarpole` folder, with the PC version **stopped**:
   ```bat
   .venv\Scripts\activate
   set DATABASE_URL=<External Database URL>
   python manage.py loaddata solarpole-sauvegarde-AAAAMMJJ-HHMM.json
   ```
   Do this **before** anyone enters data online. The online database should only contain the administrator
   created in step 2. After loading, log in with the user accounts from the backup.

This path was tested: a demo database of 1 476 records was moved from SQLite to PostgreSQL and came out identical,
with the same stock totals and the same average costs (CMUP).

## Backups

- **Automatic:** Render keeps the database restorable to any moment of the last 3 days (point-in-time recovery).
  Use `solarpole-db` → Recovery in an emergency.
- **Weekly, by the client:** Paramètres société → **Sauvegarde complète** → Télécharger, then keep the file on a USB key or in a cloud drive.
  This is the copy that protects against everything else, including losing access to the Render account.

## How a change goes online (for the client's changes with Claude Code)

```
branch → pull request into "test" → tests pass → test copy updates → client checks it
       → pull request "test" → "main" → tests pass → live program updates (about 3–5 min)
```

`CLAUDE.md` tells Claude Code these rules: tests, French translations, no data deletion, and which changes must be
checked by the maintainer first (stock, costing and paint rules, migrations that change existing data, security, hosting).

## If something goes wrong

- **A deploy fails:** Render keeps the previous version running. Look at the logs: `solarpole` → Logs.
- **A bad change is already online:** on GitHub, revert the pull request (the **Revert** button). The previous version then goes back online automatically.
- **Wrong data was saved:** correct it in the program with an opposite movement. If many records are wrong, restore the database to a moment before the problem (Recovery), after warning the users.
