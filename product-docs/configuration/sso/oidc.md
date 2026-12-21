# OpenID Connect (OIDC)

### Configure CISO Assistant with OpenID Connect (OIDC)

Once you've retrieved the **Client ID**, the **Client Secret** and the **Issuer URL** (sometimes called the discovery or `.well-known` URL) from your provider, the configuration on CISO Assistant is pretty simple.<br>

1.  Log in into CISO Assistant as an **administrator > Extra > Settings**

    <figure><img src="../../.gitbook/assets/image (9).png" alt=""><figcaption></figcaption></figure>
2.  Navigate to **SSO** settings

    <figure><img src="../../.gitbook/assets/image (2) (1) (1) (1).png" alt=""><figcaption></figcaption></figure>
3.  **Enable SSO**

    <figure><img src="../../.gitbook/assets/image (3) (1) (1) (1).png" alt=""><figcaption></figcaption></figure>
4.  Select the **OpenID Connect** provider

    <figure><img src="../../.gitbook/assets/image (4) (1) (1) (1).png" alt=""><figcaption></figcaption></figure>
5.  Enter the **Client ID**

    <figure><img src="../../.gitbook/assets/image (5) (1).png" alt=""><figcaption></figcaption></figure>
6.  Enter the **Client secret**

    <figure><img src="../../.gitbook/assets/image (6) (1).png" alt=""><figcaption></figcaption></figure>
7. Enter the **Server URL**
8. If your identity provider requires other OAuth scopes, open **Advanced settings** and enter them as a comma-separated list in **Additional scopes**. They are appended to the default `openid`, `profile`, and `email` scopes.
9. And that's it! Don't forget to **click the 'Save' button**
10. You should now be able to see the **Login with SSO** button

<div align="left" data-full-width="false"><figure><img src="../../.gitbook/assets/image (8).png" alt="" width="375"><figcaption></figcaption></figure></div>

{% hint style="warning" %}
<mark style="color:orange;">By default, a user needs an existing account in CISO Assistant to log in with SSO.</mark> To create accounts automatically at the first SSO login, enable [Auto-provisioning (JIT)](README.md#auto-provisioning-jit).
{% endhint %}

{% hint style="info" %}
CISO Assistant only accepts an email address the identity provider vouches for, through the standard `email_verified` claim or Microsoft's `xms_edov` claim.

* If the provider reports the address as verified, the login proceeds. The address is then read from the provider's `email` claim only: a login that carries a verified status but no `email` claim is refused.
* If the provider reports it as unverified, the login is always refused. The user sees "Your identity provider reports your email address as unverified" and must fix it at the provider.
* If the provider does not report verification at all, the login is refused unless **This identity provider does not report whether email addresses are verified** is enabled under **Advanced settings**. The user then sees "Your identity provider did not confirm your email address".

Enable that option only for providers that do not report verification, typically Microsoft Entra ID unless it is configured to provide the `xms_edov` claim. When this option is enabled, CISO Assistant trusts the email address supplied by the provider, so users must not be able to choose or change it themselves. Keep it disabled for Keycloak, Okta, Google Workspace and Auth0, which report verification status.
{% endhint %}

{% hint style="warning" %}
**Before upgrading from a version that did not apply this rule**

Existing OIDC configurations are upgraded with **This identity provider does not report whether email addresses are verified** enabled, so providers that do not report verification keep working. That option does not cover users the provider explicitly reports as unverified (`email_verified: false`): they are refused after the upgrade, including users who logged in with SSO before, and no CISO Assistant setting lets them back in.

Check your identity provider before upgrading and mark the affected email addresses as verified there. In Keycloak, this typically concerns users created from the admin console or the admin API, whose **Email verified** flag is off by default, and LDAP-federated users when **Trust Email** is off on the federation. Keep a local administrator account available during the upgrade so that you can still log in if SSO users are refused.
{% endhint %}

{% hint style="info" %}
CISO Assistant automatically sends a standards-compliant `state` and `nonce` on every OIDC authorization request (43 characters matching `^[A-Za-z0-9-._~]{43,128}$`), and validates the `nonce` claim returned in the `id_token`. No configuration is required. This is helpful for identity providers that enforce format or length constraints on these parameters. Per OIDC Core 3.1.3.7, the `nonce` sent in the authorization request must be present and match in the `id_token` — a missing or mismatched nonce will reject the login.
{% endhint %}

### Single Logout

Turn on **Enable service provider-initiated single logout** in the SSO settings to close the OIDC session at the identity provider when users log out of CISO Assistant (see [Single Logout](README.md#single-logout) for the general behavior). It additionally requires:

* an `end_session_endpoint` in the provider's OpenID configuration, and
* `<frontend_url>/login` registered as an allowed post-logout redirect URI on the OIDC client.

CISO Assistant calls the end-session endpoint with `client_id`, `id_token_hint`, and that post-logout redirect URI.

{% hint style="info" %}
With Microsoft Entra ID, OIDC logout still prompts the user to select an account, because Entra ignores the standard `id_token_hint`. The logout itself works, but the prompt cannot be suppressed without Entra-specific configuration. For a prompt-free single logout with Entra ID, use SAML instead.
{% endhint %}
