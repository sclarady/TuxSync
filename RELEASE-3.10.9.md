# TuxSync 3.10.9

* Signs in with TuxSync's own Google Cloud project (project "tuxsync"), which is set up for Google's app
  verification. Earlier builds used a personal test project.
  - If you are already signed in, nothing changes until you sign in again: your saved sign-in keeps working with
    the client it was made with. To move to the new project, remove TuxSync's access in your Google account
    (Security, Third-party apps with account access), then click Sign in with Google in TuxSync.
  - If you ever ran `tuxsync setup --client-secret FILE`, that file in ~/.config/cleardrive/ still takes priority.
    Delete ~/.config/cleardrive/client_secret.json to use the built-in client.
* While Google reviews the app, the project is in testing: only invited testers can sign in, and Google ends a
  tester's sign-in after seven days. The guide's troubleshooting section now explains both messages.
* Website: the download button now links to the .deb, with a note that sign-in is limited to testers for now.
  The footer hint about copying the email address is kept on both pages.
* Website: new terms of service page (terms.html), linked from the menu and footer of every page, for the
  Terms of service link on Google's consent screen.
