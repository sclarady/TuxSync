

# TuxSync-
TuxSync 

tuxsync.com

<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>TuxSync: sync client for Google Drive on Linux</title>
<link rel="canonical" href="https://tuxsync.com/">
<meta name="description" content="TuxSync keeps a folder on your Linux computer in step with your Google Drive. Free, no server, sign in with Google.">
<link rel="stylesheet" href="style.css">
</head>
<body>
<!-- Before publishing, fill in the highlighted items: the support email address and the download link. -->
<header class="site"><div class="wrap">
<a class="brand" href="index.html">TuxSync</a>
<nav><a href="index.html#features">Features</a><a href="index.html#signin">Sign-in</a><a href="privacy.html">Privacy</a><a href="TuxSync-User-Guide.pdf">User guide</a></nav>
</div></header>

<main class="wrap">
<section class="hero">
<h1>Your Google Drive, in a folder on Linux.</h1>
<p class="lead">TuxSync keeps a folder on your computer in step with your Google Drive. Download it, sign in with your Google account, and start using it.</p>
<p><a class="btn" href="[DOWNLOAD-LINK]"><span class="todo">Download for Debian, Ubuntu, Mint and KDE neon</span></a><a class="btn alt" href="TuxSync-User-Guide.pdf">Read the user guide (PDF)</a></p>
<p style="color:var(--muted)">Works with Kubuntu, Ubuntu, Linux Mint, Debian and KDE neon. One command installs it: <code>sudo apt install ./tuxsync_VERSION_all.deb</code></p>
</section>

<img class="shot" src="img/window.png" alt="The TuxSync window showing an Up to date status card, sync mode and interval settings">

<h2 id="features">What it does</h2>
<div class="grid">
<div class="card"><h3>Three ways to sync</h3><p>Download-only mirror (the safe default), two-way sync, or one-way backup to Drive.</p></div>
<div class="card"><h3>Safe by design</h3><p>Deleted files go to Drive's trash or a local recovery folder. Conflicts keep both copies. Large batches of deletions wait for your approval.</p></div>
<div class="card"><h3>Back up other folders</h3><p>Add extra folders from anywhere on your computer. Backups only upload and keep earlier versions.</p></div>
<div class="card"><h3>You choose how often</h3><p>Check for changes every 1 to 60 minutes, and watch the progress bar fill as it syncs.</p></div>
<div class="card"><h3>In your file manager</h3><p>Right-click to open a file in Google Drive or copy its link. Google Docs link files open in your browser. Works in Dolphin, Nemo and Nautilus.</p></div>
<div class="card"><h3>Your accounts</h3><p>Sign out, or switch to another Google account with its own folder, without touching your files.</p></div>
</div>

<h2 id="signin">Signing in</h2>
<p>TuxSync opens Google's own sign-in page in your web browser. You sign in there, with your usual two-step verification. TuxSync never sees your password. It only receives a token that stays on your computer, and you can sign out or revoke access at any time.</p>
<img class="shot" src="img/welcome.png" alt="The TuxSync welcome window with a Sign in with Google button" style="width:100%;max-width:520px">

<h2>Privacy in one paragraph</h2>
<div class="note">TuxSync runs entirely on your computer. There is no TuxSync server, no account with us, no analytics and no tracking. Your files travel directly between Google and your computer. Read the full <a href="privacy.html">privacy policy</a>.</div>

<h2>Requirements</h2>
<table>
<tr><th>You need</th><th>Details</th></tr>
<tr><td>A Linux desktop</td><td>Debian, Ubuntu, Linux Mint, Kubuntu or KDE neon. Python 3.10 or newer, installed by the package.</td></tr>
<tr><td>A Google account</td><td>A personal Google account with Google Drive.</td></tr>
<tr><td>A web browser</td><td>Used once, to sign in.</td></tr>
</table>
<p>TuxSync does not sync Shared drives, and Google Docs, Sheets and Slides appear as small link files that open in your browser.</p>
</main>
<footer><div class="wrap">
<p>TuxSync is developed by Shawn M. Clarady. Copyright &copy; 2026 Shawn M. Clarady. Licence: the <a href="https://www.gnu.org/licenses/gpl-3.0.html">GNU General Public License, version 3</a>.</p>
<p>TuxSync is an independent project. It is not affiliated with, endorsed by or sponsored by Google. Google Drive is a trademark of Google LLC.</p>
<p><a href="privacy.html">Privacy policy</a> &middot; <a href="mailto:[SUPPORT-EMAIL]"><span class="todo">[SUPPORT-EMAIL]</span></a></p>
</div></footer>
</body>
</html>

<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>TuxSync privacy policy</title>
<link rel="canonical" href="https://tuxsync.com/privacy.html">
<meta name="description" content="How TuxSync handles your Google data: it stays on your computer.">
<link rel="stylesheet" href="style.css">
</head>
<body>
<!-- Before publishing, fill in the highlighted items: the support email address and the download link. -->
<header class="site"><div class="wrap">
<a class="brand" href="index.html">TuxSync</a>
<nav><a href="index.html#features">Features</a><a href="index.html#signin">Sign-in</a><a href="privacy.html">Privacy</a><a href="TuxSync-User-Guide.pdf">User guide</a></nav>
</div></header>

<main class="wrap">
<h1>TuxSync privacy policy</h1>
<p class="lead">Last updated: December 11, 2026</p>

<div class="note"><strong>In short.</strong> TuxSync runs on your computer. The developer operates no server, receives none of your data, and cannot read your files. TuxSync talks only to Google, to sync the Google Drive you choose.</div>

<p>"TuxSync" is a desktop app for Linux, developed by Shawn M. Clarady ("the developer", "I"), that keeps a folder on your computer in step with your Google Drive. This policy explains what Google data TuxSync accesses, how it uses it, where it is kept, and how you can remove it.</p>

<h2>1. What TuxSync accesses</h2>
<p>When you sign in with Google and approve access, TuxSync can use the Google Drive permission <code>https://www.googleapis.com/auth/drive</code>. Through it, the app on your computer accesses:</p>
<ul>
<li><strong>Your account name and email address</strong>, to show which account is signed in and to notice when a folder was synced with a different account.</li>
<li><strong>Information about your files and folders</strong>: names, identifiers, locations, types, sizes, checksums, modification times and whether an item is in the trash.</li>
<li><strong>The contents of your files</strong>, to download them to your computer and to upload changes or backups you choose.</li>
<li><strong>The list of changes</strong> in your Drive, to find what is new since the last check.</li>
</ul>
<p>TuxSync does not access your Gmail, Calendar, Photos or any other Google service. It does not change who a file is shared with.</p>

<h2>2. How the data is used</h2>
<p>Only to provide the features you see in the app: downloading your Drive to your chosen folder, uploading local changes (in two-way and backup modes), backing up folders you add, moving files to the trash when you delete them, and showing sync status. TuxSync does not use your data for advertising, profiling, analytics, or training any model.</p>

<h2>3. Where the data is kept</h2>
<p>All of it stays on your computer. There is no TuxSync server.</p>
<table>
<tr><th>What</th><th>Where on your computer</th></tr>
<tr><td>Your synced files</td><td>The folder you chose, by default <code>~/Google Drive</code></td></tr>
<tr><td>Sign-in token</td><td><code>~/.config/cleardrive/token.json</code>, readable only by your user</td></tr>
<tr><td>Settings</td><td><code>~/.config/cleardrive/config.json</code></td></tr>
<tr><td>Sync history (file names, identifiers, checksums)</td><td><code>~/.local/state/cleardrive/</code></td></tr>
<tr><td>Log file (may include file names)</td><td><code>~/.local/state/cleardrive/cleardrive.log</code></td></tr>
<tr><td>Recovery folder for items deleted on Drive</td><td><code>~/.local/share/cleardrive/trash/</code></td></tr>
</table>

<h2>4. Sharing and transfers</h2>
<p>TuxSync sends data only between your computer and Google, over encrypted connections. It does not send your data, file names, or any usage information to the developer or to any other third party. It does not sell data, and no person, including the developer, can read your files through TuxSync.</p>

<h2>5. Google API Services User Data Policy</h2>
<p>TuxSync's use and transfer to any other app of information received from Google APIs will adhere to the <a href="https://developers.google.com/terms/api-services-user-data-policy">Google API Services User Data Policy</a>, including the Limited Use requirements.</p>

<h2>6. How long it is kept, and how to remove it</h2>
<p>Data stays on your computer until you remove it. You can:</p>
<ul>
<li><strong>Sign out</strong> in the app, or run <code>tuxsync signout --revoke</code>. This deletes the sign-in token from your computer and revokes TuxSync's access at Google. Your files are not touched.</li>
<li><strong>Revoke access from Google</strong> in your Google Account, under the apps and services that have access to your account.</li>
<li><strong>Forget the sync history</strong> with <code>tuxsync reset --yes</code>.</li>
<li><strong>Delete everything TuxSync stored</strong> by removing the folders listed in section 3, after uninstalling the app. Your files in Google Drive are not deleted by TuxSync uninstalling.</li>
</ul>

<h2>7. Security</h2>
<p>The sign-in token is saved in a file that only your user account can read. Downloads are checked against Google's checksum before they replace anything. Deletions go to Google Drive's trash or a local recovery folder, never a permanent delete, and large batches wait for your approval. If you suspect your token has leaked, revoke access as described above.</p>

<h2>8. This website</h2>
<p>This website is a set of static pages. It sets no cookies and uses no analytics or advertising. The company that hosts it, GitHub (through GitHub Pages), may keep ordinary server logs such as IP addresses.</p>

<h2>9. Children</h2>
<p>TuxSync is not directed at children under 13, and the developer does not knowingly collect information from them. The developer collects no information from anyone.</p>

<h2>10. Changes to this policy</h2>
<p>If TuxSync's handling of data changes, this page will be updated before the change is released, and the date above will change.</p>

<h2>11. Contact</h2>
<p>Questions or requests: <a href="mailto:[SUPPORT-EMAIL]"><span class="todo">[SUPPORT-EMAIL]</span></a>.</p>
</main>
<footer><div class="wrap">
<p>TuxSync is developed by Shawn M. Clarady. Copyright &copy; 2026 Shawn M. Clarady. Licence: the <a href="https://www.gnu.org/licenses/gpl-3.0.html">GNU General Public License, version 3</a>.</p>
<p>TuxSync is an independent project. It is not affiliated with, endorsed by or sponsored by Google. Google Drive is a trademark of Google LLC.</p>
<p><a href="privacy.html">Privacy policy</a> &middot; <a href="mailto:[SUPPORT-EMAIL]"><span class="todo">[SUPPORT-EMAIL]</span></a></p>
</div></footer>
</body>
</html>

:root{--bg:#ffffff;--fg:#1b2430;--muted:#5a6676;--line:#dfe4ea;--accent:#0f766e;--accent-fg:#ffffff;--card:#f5f7f9;--code:#eef1f4}
@media (prefers-color-scheme:dark){:root{--bg:#10161d;--fg:#e6ebf1;--muted:#9aa7b6;--line:#26303b;--accent:#2dd4bf;--accent-fg:#06201d;--card:#17202a;--code:#1d2833}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:17px/1.65 system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif}
a{color:var(--accent)}
.wrap{max-width:860px;margin:0 auto;padding:0 20px}
header.site{border-bottom:1px solid var(--line)}
header.site .wrap{display:flex;align-items:center;justify-content:space-between;gap:16px;padding-top:16px;padding-bottom:16px;flex-wrap:wrap}
.brand{font-weight:700;font-size:1.2rem;letter-spacing:.2px;color:var(--fg);text-decoration:none}
nav a{margin-left:18px;color:var(--muted);text-decoration:none}
nav a:hover{color:var(--fg)}
h1{font-size:2.3rem;line-height:1.2;margin:.2em 0 .3em}
h2{font-size:1.45rem;margin:2.2em 0 .5em}
h3{font-size:1.1rem;margin:1.6em 0 .3em}
.lead{font-size:1.2rem;color:var(--muted);max-width:40em}
.hero{padding:56px 0 24px}
.btn{display:inline-block;background:var(--accent);color:var(--accent-fg);padding:12px 22px;border-radius:10px;font-weight:600;text-decoration:none;margin:8px 10px 8px 0}
.btn.alt{background:transparent;color:var(--fg);border:1px solid var(--line)}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:16px;margin:20px 0}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px 18px}
.card h3{margin-top:0}
img.shot{max-width:100%;height:auto;border:1px solid var(--line);border-radius:10px;display:block;margin:14px 0}
code,pre{background:var(--code);border-radius:6px;font:0.92em ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
code{padding:2px 6px}
pre{padding:12px 14px;overflow-x:auto}
table{border-collapse:collapse;width:100%;margin:14px 0}
th,td{border-bottom:1px solid var(--line);text-align:left;padding:9px 10px;vertical-align:top}
th{color:var(--muted);font-weight:600}
.note{border-left:4px solid var(--accent);background:var(--card);padding:10px 16px;border-radius:0 8px 8px 0;margin:18px 0}
.todo{background:#fff3cd;color:#5c4400;padding:1px 5px;border-radius:4px}
footer{border-top:1px solid var(--line);margin-top:56px;padding:24px 0;color:var(--muted);font-size:.92rem}
@media(max-width:560px){h1{font-size:1.8rem}.hero{padding-top:32px}}
code{overflow-wrap:anywhere}
td,th{overflow-wrap:anywhere}
.btn{max-width:100%}
