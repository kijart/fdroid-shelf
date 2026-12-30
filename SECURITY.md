# Security policy

## Supported versions

Only the latest release gets security fixes.

## Reporting a vulnerability

Please report vulnerabilities privately: open the **Security** tab of the repository and choose **Report a
vulnerability**. Do not open a public issue.

A useful report includes what an attacker can achieve, the steps to reproduce it and the version of the image.

This is a personal project maintained in spare time, so replies are best effort, usually within a week.

## Scope

In scope:

- the signing key, its password or the GitHub token reaching the web server, the logs or another host;
- an APK with an unexpected signature being published;
- a downloaded file or a setting that writes outside its folder or runs commands;
- the workflows that publish the image.

Out of scope:

- the missing authentication and the trust in the first APK of each app: both are documented;
- attacks that need access to the server or to its files;
- vulnerabilities in fdroidserver, Debian or nginx, which are better reported to those projects.
