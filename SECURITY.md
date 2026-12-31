# Security policy

## Supported versions

Only the latest version gets fixes. This is a beta made by one person in their free time.

## Reporting a problem

Please do not open a public issue for a security problem. Use "Report a vulnerability" in the Security tab of this repository: only the maintainer can read it.

Never send your password, your VIN or the position of your car. The diagnostics file hides them, but check it before you share it.

## Good to know

- Your Nissan login stays in your Home Assistant and is used only to sign in to Nissan's servers.
- The Google (Firebase) key in `push.py` is not a secret: it is the public key of the MyNISSAN app, the same in every copy. Receiving the messages of a car needs the login of its owner.

For problems of the original integration, see https://github.com/dan-r/HomeAssistant-NissanConnect
