# SAML

{% hint style="danger" %}
<mark style="color:$danger;">Please note: if OIDC mode has ben configured before, you must</mark> <mark style="color:$danger;"></mark><mark style="color:$danger;">**reset the Client ID field to**</mark><mark style="color:$danger;">**&#x20;**</mark><mark style="color:$danger;">**`0`**</mark><mark style="color:$danger;">**&#x20;**</mark><mark style="color:$danger;">**in the OIDC tab and save**</mark> <mark style="color:$danger;"></mark><mark style="color:$danger;">before proceeding.</mark>

<img src="../../.gitbook/assets/image (11).png" alt="" data-size="original">

<mark style="color:$danger;">Failure to do so will prevent proper SAML configuration. This behavior is known and will be addressed in future releases.</mark>
{% endhint %}

{% tabs %}
{% tab title="General configuration" %}
### Configure CISO Assistant with SAML

Once you've retrieved the **IdP Entity ID,** the **Metadata URL** and the **Entity ID** from your provider (see the list of providers for specific details), the configuration on CISO Assistant is pretty simple.

1.  Log in into CISO Assistant as an **administrator > Extra > Settings**<br>

    <figure><img src="../../.gitbook/assets/Screenshot 2024-09-02 12.31.25.png" alt=""><figcaption></figcaption></figure>
2.  **Enable SSO**

    <figure><img src="../../.gitbook/assets/Screenshot 2024-09-02 12.32.06.png" alt=""><figcaption></figcaption></figure>
3.  Enter the <mark style="color:purple;">**Idp Entity ID**</mark><br>

    <figure><img src="../../.gitbook/assets/Screenshot 2024-09-02 12.32.42.png" alt=""><figcaption></figcaption></figure>
4.  Choose the option 1 or 2 depending of your provider and fill <mark style="color:purple;">**Metadata URL**</mark> or <mark style="color:purple;">**SSO URL**</mark>, <mark style="color:purple;">**SLO URL**</mark>, <mark style="color:purple;">**x509 certificate**</mark> retrieved from your provider<br>

    <figure><img src="../../.gitbook/assets/Screenshot 2024-09-02 12.33.52 (1).png" alt=""><figcaption></figcaption></figure>
5.  Check that the <mark style="color:purple;">**SP Entity ID**</mark> is similar to the **Entity/Client ID** specified on your provider<br>

    <figure><img src="../../.gitbook/assets/ciso-sso-step-4.png" alt=""><figcaption></figcaption></figure>
6. And that's it! Don't forget to save changes
7.  You should now be able to see the **Login with SSO** button<br>

    <figure><img src="../../.gitbook/assets/ciso-sso-step-6.png" alt=""><figcaption></figcaption></figure>
{% endtab %}

{% tab title="Advanced settings" %}
* **Allow single label domains**: This allows you to authenticate through SAML on a single-label domain (e.g. `https://ciso-assistant:8443`). If this is left unchecked, the only host forms allowed are:
  * IPv4
  * IPv6
  * FQDN (e.g. https://www.example.com/)
  * `localhost`
*   **Authn request signed**: allows the Service Provider (SP) to digitally sign the SAML authentication request sent to the Identity Provider (IdP).

    This option should be enabled if your IdP requires signed authentication requests or if you are looking to enforce additional security on SAML authentication flows:

    <figure><img src="../../.gitbook/assets/image (83).png" alt=""><figcaption></figcaption></figure>
{% endtab %}
{% endtabs %}

### Single Logout

Turn on **Enable service provider-initiated single logout** in the SSO settings to close the SAML session at the identity provider when users log out of CISO Assistant (see [Single Logout](README.md#single-logout) for the general behavior).

It also needs the identity provider's Single Logout Service URL. When you configure the identity provider by **Metadata URL**, this is read automatically from the metadata — the **SLO URL** field is only used when you configure the identity provider manually.

Some identity providers require signed logout requests. In that case, enable **Logout request signed** in the advanced SAML settings and configure the SP private key and certificate — and register that SP certificate with the identity provider so it can verify the signature. Microsoft Entra ID, for example, rejects unsigned SAML logout requests.

{% hint style="warning" %}
<mark style="color:orange;">By default, a user needs an existing account in CISO Assistant to log in with SSO.</mark> To create accounts automatically at the first SSO login, enable [Auto-provisioning (JIT)](README.md#auto-provisioning-jit).
{% endhint %}
