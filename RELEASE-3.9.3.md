# TuxSync 3.9.3

First release build with the Google sign-in client bundled, so a new user needs no `client_secret.json`: install the package, click **Sign in with Google**, and sign in on Google's own page.

* No program changes since 3.9.2. The version number is bumped so apt treats this as an upgrade.
* The client file is not part of the source tree (it is in `.gitignore`); it is added only when the package is built.
* Until Google verifies the app, new users see an "unverified app" screen and click **Advanced**, then **Go to TuxSync (unsafe)**.
