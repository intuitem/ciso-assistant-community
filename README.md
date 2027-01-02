<p align="center">
Star the project 🌟 to get releases notification and help growing the community!
</p>

<p align="center">
    <a href="https://trendshift.io/repositories/9343" target="_blank"><img src="https://trendshift.io/api/badge/repositories/9343" alt="intuitem%2Fciso-assistant-community | Trendshift" style="width: 250px; height: 55px;" width="250" height="55"/></a>
    <br />
    <a href="https://intuitem.com">intuitem.com</a>
    ·
    <a href="https://intuitem.com/trial">SaaS Free trial</a>
    ·
    <a href="https://intuitem.releasedhub.com/ciso-assistant-public/roadmap/d738f2fd">Roadmap</a>
    ·
    <a href="https://intuitem.gitbook.io/ciso-assistant" target="_blank">Docs</a>
    ·
    <a href="#supported-languages-">Languages</a>
    ·
    <a href="https://discord.gg/qvkaMdQ8da">Discord</a>
    ·
    <a href="#supported-frameworks-">Frameworks</a>
    <br />

</p>

![](gh_banner.png)

![GitHub Release](https://img.shields.io/github/v/release/intuitem/ciso-assistant-community?style=for-the-badge)
![GitHub contributors](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fintuitem.github.io%2Fmetrics%2Factivity%2Fsummary.json&query=%24.trends.contributors.total&label=contributors&style=for-the-badge&color=%235D4596)
![GitHub Repo stars](https://img.shields.io/github/stars/intuitem/ciso-assistant-community?style=for-the-badge)
![GitHub forks](https://img.shields.io/github/forks/intuitem/ciso-assistant-community?style=for-the-badge&color=%235D4596)
![Discord](https://img.shields.io/discord/1155083727932764190?style=for-the-badge&label=Discord)
<a href="https://intuitem.gitbook.io/ciso-assistant"><img src="https://img.shields.io/static/v1?message=Documentation&logo=gitbook&logoColor=ffffff&label=%20&labelColor=5c5c5c&color=F4E28D&style=for-the-badge"></a>
<a href="https://intuitem.gitbook.io/ciso-assistant/api-documentation/api-reference"><img src="https://img.shields.io/static/v1?message=API&logo=swagger&label=%20&style=for-the-badge"></a>

CISO Assistant offers a fresh perspective on Cybersecurity Management and **GRC** (Governance, Risk, and Compliance) practices:

- Designed as a central hub to connect multiple cybersecurity concepts with smart linking between objects,
- Built as a **multi-paradigm** tool that adapts to different backgrounds, methodologies, and expectations,
- Explicitly **decouples** compliance from cybersecurity controls, enabling reusability across the platform,
- Promotes **reusability** and interlinking instead of redundant work,
- Developed with an **API-first** approach to support both UI interaction and external **automation**,
- Comes packed with a wide range of built-in standards, security controls, and threat libraries,
- Offers an **open format** to customize and reuse your own objects and frameworks,
- Includes built-in **risk assessment** and **remediation tracking** workflows,
- Supports custom frameworks via a simple syntax and flexible tooling,
- Provides rich **import/export** capabilities across various channels and formats (UI, CLI, Kafka, reports, etc.).

![Single Hub](single_hub.png)

Our vision is to create a **one-stop-shop** for cybersecurity management—modernizing GRC through **simplification** and **interoperability**.

As practitioners working with cybersecurity and IT professionals, we've faced the same issues: tool fragmentation, data duplication, and a lack of intuitive, integrated solutions. CISO Assistant was born from those lessons, and we're building a community around **pragmatic**, **common-sense** principles.

We’re constantly evolving with input from users and customers. Like an octopus 🐙, CISO Assistant keeps growing extra arms—bringing clarity, automation, and productivity to cybersecurity teams while reducing the effort of data input and output.

[![CodeFactor](https://www.codefactor.io/repository/github/intuitem/ciso-assistant-community/badge)](https://www.codefactor.io/repository/github/intuitem/ciso-assistant-community)
[![API Tests](https://github.com/intuitem/ciso-assistant-community/actions/workflows/backend-api-tests.yml/badge.svg)](https://github.com/intuitem/ciso-assistant-community/actions/workflows/backend-api-tests.yml)
[![Functional Tests](https://github.com/intuitem/ciso-assistant-community/actions/workflows/functional-tests.yml/badge.svg?branch=main)](https://github.com/intuitem/ciso-assistant-community/actions/workflows/functional-tests.yml)
[![FOSSA Status](https://app.fossa.com/api/projects/git%2Bgithub.com%2Fab-smith%2Fciso-assistant-community.svg?type=small)](https://app.fossa.com/projects/git%2Bgithub.com%2Fab-smith%2Fciso-assistant-community?ref=badge_small)
[![Plumber Score](https://score.getplumber.io/github.com/intuitem/ciso-assistant-community.svg)](https://score.getplumber.io/github.com/intuitem/ciso-assistant-community)

---

## Quick Start 🚀

> [!TIP]
> The easiest way to get started is through the [free trial of cloud instance available here](https://intuitem.com/trial).

Alternatively, once you have _Docker_ and _Docker-compose_ installed, on your workstation or server:

clone the repo:

```sh
git clone --single-branch -b main https://github.com/intuitem/ciso-assistant-community.git
```

and run the starter script

```sh
./docker-compose.sh     # Linux/MacOS
./docker-compose.ps1    # Windows
```

If you are looking for other installation options for self-hosting, check the [config builder](./config/) and the [docs](https://intuitem.gitbook.io/ciso-assistant).

> [!NOTE]
> The docker-compose script uses prebuilt Docker images supporting most of the standard hardware architecture.
> If you're using **Windows**, make sure to have [Docker Desktop with WSL2](https://www.docker.com/products/docker-desktop/) installed and trigger the PowerShell script. It will feed Docker Desktop on your behalf.

The docker compose file can be adjusted to pass extra parameters to suit your setup (e.g. Mailer settings).

> [!WARNING]
> If you're getting warnings or errors about image's platform not matching host platform, raise an issue with the details and we'll add it shortly after. You can also use `docker-compose-build.sh` instead (see below) to build for your specific architecture.

> [!CAUTION]
> Don't use the `main` branch code directly for production as it's the merge upstream and can have breaking changes during our development. Either use the `tags` for stable versions or prebuilt images.

---

## Features

![Current features](features.png)

<!-- FEATURES:START -->
<details>
<summary><strong>📋 Full feature list</strong> — click to expand (searchable, 73 features)</summary>

**Compliance & frameworks**
- Audit and campaigns management
- Automatic mapping
- Mapping explorer
- Custom frameworks supported
- 200+ frameworks included
- Policies management
- Document management
- Evidence management

**Risk management**
- Risk assessments and registers
- EBIOS RM module
- Threat modeling
- Risk acceptance workflows
- Business Impact Analysis
- Cyber Risk Quantification
- Risk trajectory & projection
- Vulnerability management
- Vulnerability enrichment
- Security advisories & CWE
- TTP catalogs

**Third-party risk**
- Third-party risk management
- Contracts management
- DORA register of information
- External security ratings

**Operations & remediation**
- Action plan tracking and prioritization
- Findings tracking
- Recommendations engine
- Control plan
- Task management
- Kanban boards
- Periodic checks
- Technical posture management
- Exceptions tracking
- Incidents management
- DORA incident reporting
- Validation & approval flows
- Email reminders

**Reporting & analytics**
- Analytics and dashboards
- Reports generation
- Automated quality checks
- Advanced insights
- Custom metrics tracking
- Power BI connector

**Collaboration & productivity**
- Assignments & respondent mode
- Requests management
- Quick forms
- Comments & collaboration
- Universal search
- Command palette
- In-app notifications center

**Automation & integrations**
- Workflow automation
- Comprehensive REST API
- CLI for automation
- Data import wizard
- Kafka integration
- MCP support
- AI assistant with RAG
- Outgoing webhooks
- Jira & ServiceNow integrations
- Consultant features (e.g. single-domain export/import)

**Security & access**
- Flexible RBAC
- SSO with SAML or OIDC
- MFA with TOTP and security keys
- SCIM provisioning
- Audit log

**Privacy**
- GDPR processings

**Programme management**
- Project management
- Responsibility matrices

**Platform**
- Portals & trust center
- Custom fields
- Multi-level domains
- Kubernetes (Helm) deployment
- Open Source
- Available in 28 languages

</details>
<!-- FEATURES:END -->

Upcoming features are listed on the roadmap.

CISO Assistant is developed and maintained by [Intuitem](https://intuitem.com/), a company specialized in Cybersecurity, Cloud, and Data/AI.

---

## Core Concepts

Here’s an extract of some of the building blocks in CISO Assistant to illustrate the decoupling concept that encourages reusability:

![Core Objects](core_objects.png)

For full details, check the [data model documentation](documentation/architecture/data-model.md).

---

## Decoupling Concept

At the heart of CISO Assistant lies the **decoupling principle**, which enables powerful use cases and major time savings:

- Reuse past assessments across scopes or frameworks,
- Evaluate a single scope against multiple frameworks simultaneously,
- Let CISO Assistant handle reporting and consistency checks so you can focus on remediation,
- Separate control implementation from compliance tracking.

Here is an illustration of the **decoupling** principle and its advantages:

<https://github.com/user-attachments/assets/45a73241-b996-4f0e-98da-5c2a0c6c8881>

## System architecture

![](./documentation/system-architecture.png)

## End-user Documentation

Check out the online documentation on <https://intuitem.gitbook.io/ciso-assistant>.

## Setting up the local AI engine

Read more here: [AI engine](backend/chat/README.md)

## Supported frameworks 🐙

CISO Assistant ships 200+ frameworks, plus threat and TTP catalogs and reference control libraries. Versions and parts of the same standard share one line.

### Frameworks

1. ISO 27001:2022 and 27001:2013 (for legacy and migration) 🌐
2. NIST Cyber Security Framework (CSF) v1.1 and v2.0 🇺🇸
3. NIS2: directive and Implementing Regulation 2024/2690 technical and methodological requirements 🇪🇺
4. SOC2 2017 Trust Services Criteria, original and 2022 revision 🇺🇸
5. PCI DSS 4.0.1 💳
6. CMMC v2 🇺🇸
7. PSPF 🇦🇺
8. General Data Protection Regulation (GDPR): full text and GDPR.EU checklist for data controllers 🇪🇺
9. Essential Eight (Maturity Model, November 2023), current and legacy 🇦🇺
10. NYDFS 500 with 2023-11 amendments 🇺🇸
11. DORA: Act (Regulation (EU) 2022/2554), RTS (ICT risk management, incident classification, incident reporting, ICT third-party policy, TLPT, JET, oversight conduct), ITS on incident reporting and GL on costs and losses 🇪🇺
12. NIST AI Risk Management Framework 1.0 🇺🇸🤖
13. NIST SP 800-53 rev5 🇺🇸
14. Règles OIV - « Activités civiles de l'Etat » (2019) and « Transport aérien » (2016) 🇫🇷
15. CCB CyberFundamentals Framework 2023-03-01 and 2025, plus CyFun Small self-assessment 🇧🇪
16. NIST SP-800-66 rev2 (HIPAA) 🏥
17. HDS/HDH v2.0 🇫🇷
18. OWASP Application Security Verification Standard (ASVS) 4.0.3 and 5.0.0 🐝🖥️
19. RGS v2.0, including Annexe B2 🇫🇷
20. AirCyber v1.5.2 ✈️🌐
21. Cyber Resilience Act (CRA) - Annexes and obligations of manufacturers (Articles 13 and 14) 🇪🇺
22. TIBER-EU 🇪🇺
23. NIST Privacy Framework 1.0 🇺🇸
24. TISAX (VDA ISA) v5.1, v6.0.2 and v2027 🚘
25. ANSSI hygiene guide, standard and detailed versions 🇫🇷
26. NCA Essential Cybersecurity Controls ECC-1:2018 and ECC-2:2024 🇸🇦
27. FADP (Federal Act on Data Protection) 🇨🇭
28. NIST SP 800-171 rev2 (2021) and rev3 (2024) 🇺🇸
29. ANSSI : Recommandations de sécurité pour un système d'IA générative (v1.0) 🇫🇷🤖
30. NIST SP 800-218: Secure Software Development Framework (SSDF) 1.1 🖥️
31. GSA FedRAMP rev5 and 20x (Key Security Indicators) ☁️🇺🇸
32. Cadre Conformité Cyber France (3CF) v1 (2021), v2 (2024) and v3.1 (2026) ✈️🇫🇷
33. ANSSI : SecNumCloud v3.2, including Annexe 2 (recommandations aux commanditaires) ☁️🇫🇷
34. ANSSI : outil d’autoévaluation de gestion de crise cyber (v1.0.2) 💥🇫🇷
35. BSI: IT-Grundschutz-Kompendium 2023 - ISMS, ORP, CON, OPS, DER, APP, SYS, IND, NET, INF modules 🇩🇪
36. ENISA: 5G Security Controls Matrix v1.3 🇪🇺
37. OWASP Mobile Application Security Verification Standard (MASVS) 2.1.0 🐝📱
38. Agile Security Framework (ASF) - baseline - by intuitem 🤗
39. EU AI Act 🇪🇺🤖
40. FBI CJIS Security Policy 5.9.4 and 5.9.5 🇺🇸👮
41. Operational Technology Cybersecurity Controls (OTCC) 🇸🇦
42. Secure Controls Framework (SCF) 2024.2, 2025.2.2 and 2026.3 🇺🇸🌐
43. NCSC - Cyber Assessment Framework (CAF) v3.2 and v4.0, plus v4.0 IGP questionnaire 🇬🇧
44. California Consumer Privacy Act (CCPA) and its Regulations 🇺🇸
45. NCSC Cyber Essentials v3.1 🇬🇧
46. Directive Nationale de la Sécurité des Systèmes d'Information (DNSSI) Maroc 🇲🇦
47. Part-IS (Consolidated 16-10-2025) ✈️🇪🇺
48. ENS Esquema Nacional de seguridad (Real Decreto 311/2022) 🇪🇸
49. Korea ISA ISMS-P 🇰🇷
50. Swiss ICT minimum standard 🇨🇭
51. Adobe Common Controls Framework (CCF) v5 🌐
52. BSI Cloud Computing Compliance Criteria Catalogue (C5) 2020 and 2026 🇩🇪
53. Référentiel d’Audit de la Sécurité des Systèmes d’Information, ANCS Tunisie 🇹🇳
54. ECB Cyber resilience oversight expectations for financial market infrastructures 🇪🇺
55. Mindeststandard-des-BSI-zur-Nutzung-externer-Cloud-Dienste (Version 2.1) 🇩🇪
56. Formulaire d'évaluation de la maturité - niveau fondamental (DGA) 🇫🇷
57. Saudi Arabian Monetary Authority (SAMA) Cybersecurity Framework 1.0 🇸🇦
58. Guide de sécurité des données (CNIL) 🇫🇷
59. International Traffic in Arms Regulations (ITAR) 🇺🇸
60. Federal Trade Commission (FTC) Standards for Safeguarding Customer Information 🇺🇸
61. OWASP's checklist for LLM governance and security 🌐
62. ANSSI : Recommandations pour les architectures des systèmes d’information sensibles ou à diffusion restreinte (v1.2), plus OASIS tool 🇫🇷
63. CIS Benchmarks - Server Software: Kubernetes v1.10.0 and v2.0.1 🌐
64. CIS Benchmarks - Cloud Providers: AWS Foundations v7.0.0, Azure Foundations v6.0.0, GCP Foundation v5.0.0, Microsoft 365 Foundations v7.0.0, Google Workspace Foundations v1.3.0 🌐
65. CIS Benchmarks - DevSecOps Tools: GitHub v1.2.0, GitLab v1.0.1 🌐
66. CIS Benchmarks - Operating Systems: Debian 12 v2.0.0, Debian 13 v1.0.0, Ubuntu 24.04 LTS v2.0.0, Windows 11 Enterprise v5.0.1 🌐
67. De tekniske minimumskrav for statslige myndigheder 🇩🇰
68. Google SAIF framework 🤖
69. ANSSI : Recommandations relatives à l'administration sécurisée des SI (v3.0) 🇫🇷
70. APRA Prudential Standards CPS 230 (Operational Risk Management) and CPS 234 (Information Security) 🇦🇺
71. Vehicle Cyber Security Audit (VCSA) v1.1 🚘
72. Cisco Cloud Controls Framework (CCF) v3.0 ☁️🌐
73. FINMA - Circular 2023/01 - Operational risks and resilience - Banks 🇨🇭
74. Post-Quantum Cryptography (PQC) Migration Roadmap (May 2025) 🔐
75. Cloud Sovereignty Framework - 1.2.1 (Oct 2025) and June 2026 edition 🇪🇺
76. ISO 22301:2019 outline - Business continuity management systems 🌐
77. Prestataires de détection des incidents de sécurité (PDIS) - Référentiel d’exigences 🇫🇷
78. Vendor Due Diligence - simple baseline - intuitem 🌐
79. ANSSI : Points de contrôle Active Directory (AD) (Avril 2026) 🇫🇷
80. ISO 42001:2023 outline - Artificial Intelligence Management System, including Annex A 🤖🌐
81. India's Digital Personal Data Protection Act (DPDPA) - 2023 🇮🇳
82. E-ITS (Estonia's national cyber security standard) - 2024 🇪🇪
83. Microsoft cloud security benchmark v1 - ☁️🌐
84. Baseline informatiebeveiliging Overheid 2 (BIO2) v1.2 & v1.3 🇳🇱
85. ANSSI : Questionnaire MonAideCyber 🇫🇷
86. ITSP.10.171 - Protecting specified information in non-Government of Canada systems and organizations 🇨🇦
87. CISA Vendor Supply Chain Risk Management (SCRM) Template 🇺🇸
88. European Sustainability Reporting Standards (ESRS): ESRS 1/2, E1 to E5, S1 to S4 and G1 🇪🇺
89. ITIL 4 Management Practices 🌐
90. NOREA - DORA in Control Framework v3.0 🇪🇺
91. NIS-1 transposition FR 🇫🇷
92. PSSI État 🇫🇷
93. Checklist de dossier d'homologation 🇫🇷
94. Cahier des charges Label EBIOS RM v3.1 🇫🇷
95. CISA Cybersecurity Performance Goals (CPG) v2.0 🇺🇸
96. ANSSI : Référentiel Cyber France pour la réglementation NIS2 (ReCyF) v2.5 🇫🇷
97. IEC 62443 outlines: 2-1:2024, 2-4:2023, 3-2:2020, 3-3:2013, 4-1:2018, 4-2:2019 🏭🌐
98. CER Directive (Critical Entities Resilience) 🇪🇺
99. EUDI ARF — EU Digital Identity Wallet High-Level Requirements (Annex 2.02) 🇪🇺
100. UK Defence Standard 05-138 Issue 4 🇬🇧
101. Référentiel HAS - Certification des établissements de santé pour la qualité des soins 🇫🇷🏥
102. Personal Data Protection Law (PDPL) 🇸🇦
103. ABRO 2026 and ABDO 2019 (Algemene Beveiligingseisen voor Rijksoverheids- en Defensieopdrachten) 🇳🇱
104. ANSSI : Cybersécurité des systèmes industriels - Mesures détaillées 🇫🇷🏭
105. Cbw (NIS2) Control Framework v1.2 🇳🇱
106. ENISA SME Cyber Resilience Maturity Assessment (CRA) 🇪🇺
107. ISO 27701:2025 outline - Privacy Information Management System, including Annex A 🌐
108. ISO/IEC 27090:2026 outline - Addressing security threats and compromises to AI systems 🤖🌐
109. ANSSI : MonServiceSécurisé - référentiel de mesures V2 🇫🇷
110. Personal Information Protection and Electronic Documents Act (PIPEDA) 🇨🇦
111. Plumber CI/CD Security Checks 🖥️
112. UNESCO AI Maturity Framework 🤖🌐
113. OWASP Top 10 for Agentic Applications 2026 🐝🤖
114. China: Personal Information Protection Law (PIPL) and CAC Personal Information Protection Compliance Audit Measures 🇨🇳
115. OWASP Software Assurance Maturity Model (SAMM) v2.2 🐝🖥️
116. Australian Information Security Manual (ASD ISM) (September 2026) 🇦🇺
117. ITSP.10.033 - Security and privacy controls and assurance activities catalogue, with the medium impact profile (ITSP.10.033-01) 🇨🇦
118. WA Government Cyber Security Policy 2026 (Western Australia) 🇦🇺
119. ASD Essentials for enterprise IT 🇦🇺
120. BSI-Gesetz (BSIG): NIS2 implementation 2025 🇩🇪
121. Cloud and AI Development Act (CADA) proposal - Union assurance levels ☁️🤖🇪🇺
122. ISO/IEC 26585:2026 (Secure Software Development Framework) 🖥️🌐
123. ISO/IEC 27017:2026 and ISO/IEC 27018:2025 outlines - cloud security and PII protection in public clouds ☁️🌐
124. SOC-CMM 2.4.2 (Basic), plus a self-assessment with manual scoring 🌐
125. DGSSI : Guide de bonnes pratiques pour une utilisation sécurisée de l'IA (v1.0), with its self-assessment grid 🇲🇦🤖
126. Prestataires de réponse aux incidents de sécurité (PRIS) - Référentiel d’exigences v3.2 and v3.3, with the ANSSI evaluation grid checks 🇫🇷
127. ICO Data protection audit framework: the nine audit toolkits, including AI and age appropriate design 🇬🇧
128. Indonesia: Personal Data Protection Law (UU PDP, Law No. 27 of 2022) 🇮🇩
129. COBAC R-2024/01 - Gestion du risque informatique dans les établissements assujettis à la COBAC (CEMAC) 🏦🌍
130. Référentiel gouvernemental des mesures de sécurité de l’information (Québec), with its confidentiality, integrity and availability profiles 🇨🇦

### Community contributions

1. PGSSI-S v1.0 (Politique Générale de Sécurité des Systèmes d'Information de Santé) 🇫🇷
2. ANSSI : Recommandations de configuration d'un système GNU/Linux (v2.0) 🇫🇷
3. PSSI-MCAS v1.0 (Politique de sécurité des systèmes d’information pour les ministères chargés des affaires sociales) 🇫🇷
4. ANSSI : Recommandations pour la protection des systèmes d'information essentiels (v1.0) 🇫🇷
5. ANSSI : Recommandations de sécurité pour l'architecture d'un système de journalisation (v2.0) 🇫🇷
6. ANSSI : Recommandations de sécurité relatives à TLS (v1.2) 🇫🇷
7. New Zealand Information Security Manual (NZISM) v3 🇳🇿
8. Clausier de sécurité numérique du Club RSSI Santé v2024 🇫🇷
9. Référentiel National de Sécurité de l’Information (RNSI), MPT Algérie - 2020 🇩🇿
10. Misure minime di sicurezza ICT per le pubbliche amministrazioni, AGID Italia 🇮🇹
11. Framework Nazionale per la Cybersecurity, FNCS v2 and FNCS e Data Protection (Ed. 2025, v2.1), ACN Italia 🇮🇹
12. PSSIE du Bénin, ANSSI Bénin 🇧🇯
13. IGI 1300 (SI classifiés) and II 901 (SI sensibles) - SGDSN/ANSSI 🇫🇷
14. ANSSI : Recommandations sur la sécurisation des systèmes de contrôle d'accès physique et de vidéoprotection (v2.1 and v2.2) 🇫🇷
15. ANSSI : Recommandations pour un usage sécurisé d’(Open)SSH (v1.3) 🇫🇷
16. ANSSI : Recommandations de sécurité relatives à IPsec pour la protection des flux réseau (v1.1) 🇫🇷
17. ANSSI : Recommandations relatives à l'interconnexion d'un système d'information à internet (v3.0) 🇫🇷
18. Guides des mécanismes cryptographiques 🇫🇷
19. Swift Customer Security Controls Framework (CSCF) v2025, v2026 & v2027 🏦🌐
20. NIST SP 800-82 (OT) - Annex F 🏭🤖
21. RBI Master Direction 2023 - india 🏦🇮🇳
22. Loi 05-20 relative à la cybersécurité (Maroc) 🇲🇦
23. Lithuanian NIS2 Cybersecurity Law (Kibernetinio saugumo įstatymas) 🇱🇹
24. Prestataire d'audit de sécurité des systèmes d'information (PASSI) 🇫🇷
25. ANS Programme CaRE - Domaine 2 (Continuité et reprise d'activité, sauvegarde) 🇫🇷🏥
26. ANS HospiConnect HOP'EN2 (Sécurisation de l'accès au SIH) 🇫🇷🏥
27. Loi n° 09-08 relative à la protection des personnes physiques, with its requirements checklist 🇲🇦
28. Référentiel des exigences de qualification des prestataires de services cloud ☁️🇲🇦
29. AI Defense Matrix 🤖🌐
30. Zero Trust for Operational Technology (ZT OT) 🇺🇸🏭
31. T.C. CBDDO Bilgi ve İletişim Güvenliği Rehberi (BİGR) 🇹🇷
32. NCA NCNICC-1:2025, CCC-1:2020, CCC-2:2024, CSCC-1:2019, CSCC-2:2026 and DCC-1:2022 🇸🇦
33. Hungarian NIS2 audit requirements – elementary requirements of 1/2025. (I. 31.) SZTFH rendelet, structured by the 7/2024. (VI. 24.) MK rendelet protective measures 🇭🇺
34. Hungarian NIS2 protective measures catalogue (7/2024. (VI. 24.) MK rendelet, annex 2) 🇭🇺
35. BCCR–SINPE NT-RCS edition 7, categories 1 and 2 (Banco Central de Costa Rica) 🏦🇨🇷
36. JM 181101-02 - Cybersecurity and Information Security Regulation (Junta Monetaria, Dominican Republic) 🏦🇩🇴
37. R-CNMV-2024-08-MV - Cybersecurity and Information Security Regulation for the Securities Market (CNMV, Dominican Republic) 🏦🇩🇴
38. Vyhláška 409/2025 Sb. (Czech cybersecurity decree) - compliance questionnaire 🇨🇿
39. LYSS - Lyaazale Switch Security: network switch security controls (draft) 🇲🇦🌐
40. SAMA Business Continuity Management Framework and IT Governance Framework 🏦🇸🇦
41. NDMO Data Management and Personal Data Protection Standards 🇸🇦
42. INDOTEL Res. 126-2021 - Reglamento de Ciberseguridad para la Prestación del Servicio de Acceso a Internet 🇩🇴
43. Ley 172-13 - Protección Integral de los Datos Personales 🇩🇴
44. MSIA-CL v0.6 - Marco de Seguridad y Gobierno de la IA para Chile 🤖🇨🇱
45. ISO 9001:2015 and ISO 14001:2015 outlines - quality and environmental management systems 🌐
46. Marco de Ciberseguridad (MCU) v5.0, Agesic Uruguay 🇺🇾
47. Modelo de Seguridad y Privacidad de la Información (MSPI) v5.0, MinTIC Colombia 🇨🇴
48. Ley 21.663 - Ley Marco de Ciberseguridad 🇨🇱
49. Ley 29733 and D.S. 016-2024-JUS - Protección de datos personales 🇵🇪
50. Resolución SBS 504-2021 - Seguridad de la información y ciberseguridad 🏦🇵🇪
51. Ley 31814 and D.S. 115-2025-PCM - Inteligencia artificial 🤖🇵🇪
52. D. Leg. 1412, D.U. 007-2020 and regulations - Seguridad y confianza digital del sector público 🇵🇪

### Threat and TTP catalogs

1. Mitre ATT&CK v19.1 (Enterprise) and v19.2 (ICS, Mobile) - Threats and Mitigations catalogs 🌐
2. OWASP Top 10 Web (2021 & 2025) - Threat catalog 🐝🌐
3. OWASP Multi-Agentic System (MAS) Threat Modelling Guide - Threat catalog 🐝🤖
4. Hungarian NIS2 threat catalogue (7/2024. (VI. 24.) MK rendelet, annex 3) 🇭🇺
5. Mitre ATLAS v2026.07 - Threats and Mitigations catalog for AI systems 🤖🌐
6. EBIOS RM typical attack sequence and elementary actions 🇫🇷
7. intuitem Common Catalog - Threats 🌐

### Reference controls

1. Mitre D3FEND - Reference controls 🌐
2. CISO Assistant Key Reference Controls - by intuitem 🌐

### Bring your own license

- CIS Controls v8\* 🌐
- CSA CCM (Cloud Controls Matrix)\* ☁️

<br/>

> [!NOTE]
> Frameworks marked with `*` (CIS Controls v8 and CSA CCM) can't be bundled because of their licence terms. Download the official Excel file from CIS or CSA and upload it as-is from the Libraries page; CISO Assistant converts it on the fly (see the [CIS Controls and CCM guide](product-docs/configuration/libraries/special-cases/cis-controls-and-ccm.md)).

<br/>

Checkout the [library](/backend/library/libraries/) and [tools](/tools/) for the Domain Specific Language used and how you can define your own.

### Something is missing?

just ask on Github or Discord. If it's an open standard, we'll do it for you, _free of charge_ 😉

## Add your own custom library

A library can represent a framework, a threat catalog, a set of reference controls, or even a custom risk matrix.

Libraries can now be loaded **directly from Excel files**. There is no need to manually convert them to YAML beforehand—the conversion is handled internally when an Excel file is uploaded.

Take a look at the `tools` directory and its [dedicated README](tools/README.md), which describes the expected format of library source files in Excel. The `excel` subdirectory contains example XLSX files used as sources for the existing libraries and can be used as templates for creating your own.

To load a library from an Excel file, go to the **Governance → Library** page, click **Load**, and select your Excel source file. Any validation or parsing errors will be reported during the import process.

### Optional: converting libraries to YAML

While Excel files can be loaded directly, it is still possible to convert library source files to YAML using external Python scripts:

- `convert_library_v2.py` helps you generate a library from a simple Excel file. Once your items are structured in the expected format, run the script to produce the corresponding YAML file.
- The `tools` directory also contains specialized converters for specific frameworks (for example, CIS or CCM Controls).

### Creating mapping libraries

To facilitate the creation of mappings between frameworks, you can use the `prepare_mapping_v2.py` tool. It generates an Excel file based on two existing framework libraries in YAML format. After filling in the mappings, the resulting Excel file can be:

- loaded directly into the application, or
- converted to YAML using `convert_library_v2.py`.

## Community

Join our [open Discord community](https://discord.gg/qvkaMdQ8da) to interact with the team and other GRC experts.

## Testing the cloud version

> The fastest and easiest way to get started is through the [free trial of cloud instance available here](https://intuitem.com/trial).

## Testing locally 🚀

To run CISO Assistant locally in a straightforward way, you can use Docker compose.

0. Update docker

Make sure you have a recent version of docker (>= 27.0).
Podman (>= 5.0) with podman-compose (>= 1.4) works too: the Linux/macOS scripts detect it (see the [Podman guide](product-docs/installation/podman.md)).

1. Clone the repository

```sh
git clone --single-branch -b main https://github.com/intuitem/ciso-assistant-community.git
cd ciso-assistant-community
```

2. Launch docker-compose script for prebuilt images:

```sh
./docker-compose.sh     # Linux/MacOS
./docker-compose.ps1    # Windows
```

_Alternatively_, you can use this variant to build the docker images for your specific architecture:

```sh
./docker-compose-build.sh     # Linux/MacOS
./docker-compose-build.ps1    # Windows
```

When asked for, enter your email and password for your superuser.

You can then reach CISO Assistant using your web browser at [https://localhost:8443/](https://localhost:8443/)

For the following executions, use "docker compose up" (or "podman-compose up") directly.

## Setting up CISO Assistant for development

> [!WARNING]
>
> ### Important note for Windows users
>
> The best working solution for users developing on **Windows** is to use [Ubuntu](https://apps.microsoft.com/detail/9pdxgncfsczv) installed on [WSL2](https://apps.microsoft.com/detail/9p9tqf7mrm4r) (Docker is not required).
>
> It is now also possible to run and develop CISO Assistant natively on Windows without WSL2 nor Docker, but it will require some extra steps.
> Please note that the native running on Windows is still in **EXPERIMENTAL PHASE** and should **NOT** be used if you are unsure of what you are doing, or if you want to ensure stability throughout development.
> Nevertheless, we would love to hear any suggestions in order to enhance the development experience for Windows users. Please feel free to open an Issue/PR about it!

### Requirements

- Python 3.14+
- pip 25.3+
- uv 0.9+
- node 24+
- npm 10.2+
- pnpm 10.30+
- yaml-cpp (`brew install yaml-cpp libyaml` or `apt install libyaml-cpp-dev`)

<details>
<summary>[EXPERIMENTAL] Additional requirements for development on Windows without WSL2</summary>

If you want to develop the project without WSL2, you will need to install [MSYS2](https://www.msys2.org/), add the `MSYS2 UCRT64` binaries to your [system PATH environment variable](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.core/about/about_environment_variables?view=powershell-7.6#set-environment-variables-in-the-system-control-panel) (usually, the binaries are in `C:\msys64\ucrt64\bin`) and then install the following dependencies via `pacman` using `MSYS2 UCRT64`.

```sh
pacman -S mingw-w64-ucrt-x86_64-file mingw-w64-ucrt-x86_64-pango
```

You will also have to add those 2 system environment variables after installing the dependencies:

```conf
MAGIC=Full path to the `magic.mgc` file (usually `C:\msys64\ucrt64\share\misc\magic.mgc`)
WEASYPRINT_DLL_DIRECTORIES=Same path as your MSYS2 UCRT64 binaries
```

Given that the default encoding on Windows isn't `UTF-8` but `cp1252`, certain python script printing `UTF-8` characters such as emojis may cause the backend crash or malfunction in some cases (e.g. library importation).
To avoid this issue with this project, enforce the `UTF-8` encoding by adding these 2 user environment variables:

```conf
PYTHONUTF8=1
PYTHONIOENCODING=utf-8:replace
```

> [!NOTE]
>
> ### Known issues
>
> - The `libmagic` library on Windows (MIME detection) struggles to recognize an Excel file (`.xlsx`) by reading its first `2048` bits as it returns `application/octet-stream` most of the time when importing an Excel library (backend displays the warning message `[warning  ] Invalid MIME type`). This doesn't prevent the Excel file from being imported thanks to the fallback method in `backend/library/views.py:StoredLibraryViewSet.upload_library`.

</details>

### Running the backend

1. Clone the repository.

```sh
git clone git@github.com:intuitem/ciso-assistant-community.git
cd ciso-assistant-community
```

2. Create a file in the parent folder (e.g. ../myvars) and store your environment variables within it by copying and modifying the following code and replace `"<XXX>"` by your private values. Take care not to commit this file in your git repo.

**Mandatory variables**

All variables in the backend have handy default values.

**Recommended variables**

```sh
export DJANGO_DEBUG=True

# Default url is set to http://localhost:5173 but you can change it, e.g. to use https with a caddy proxy
export CISO_ASSISTANT_URL=https://localhost:8443

# Setup a development mailer with Mailpit for example
export EMAIL_HOST_USER=''
export EMAIL_HOST_PASSWORD=''
export DEFAULT_FROM_EMAIL=ciso-assistant@ciso-assistantcloud.com
export EMAIL_HOST=localhost
export EMAIL_PORT=1025
export EMAIL_USE_TLS=True  # true for STARTTLS
export EMAIL_USE_SSL=False # true for SMTPS
```

**Other variables**

```sh
# CISO Assistant will use SQLite by default, but you can setup PostgreSQL by declaring these variables
export POSTGRES_NAME=ciso-assistant
export POSTGRES_USER=ciso-assistantuser
export POSTGRES_PASSWORD=<XXX>
export POSTGRES_PASSWORD_FILE=<XXX>  # alternative way to specify password
export DB_HOST=localhost
export DB_PORT=5432  # optional, default value is 5432

# CISO Assistant will use filesystem storage backend by default.
# Only one cloud storage backend can be active at a time (USE_S3 and USE_AZURE are mutually exclusive).

# --- AWS S3 ---
# You can use a S3 Bucket by declaring these variables
# The S3 bucket must be created before starting CISO Assistant
export USE_S3=True
export AWS_STORAGE_BUCKET_NAME=<your-bucket-name>
export AWS_S3_REGION_NAME=<aws-region>  # optional, e.g., us-east-1

# S3 Authentication Option 1: Access Key (for standalone deployments or S3-compatible services)
export AWS_ACCESS_KEY_ID=<XXX>
export AWS_SECRET_ACCESS_KEY=<XXX>
export AWS_S3_ENDPOINT_URL=<your-bucket-endpoint>  # required for S3-compatible services (e.g., MinIO)

# S3 Authentication Option 2: IRSA (for Kubernetes/EKS deployments)
# When running on EKS with IAM Roles for Service Accounts (IRSA) enabled,
# these environment variables are automatically injected by the pod's service account.
# No explicit configuration is needed - just ensure USE_S3=True and AWS_STORAGE_BUCKET_NAME are set.
# export AWS_WEB_IDENTITY_TOKEN_FILE=/var/run/secrets/eks.amazonaws.com/serviceaccount/token
# export AWS_ROLE_ARN=arn:aws:iam::123456789012:role/ciso-assistant-s3-role

# --- Azure Blob Storage ---
# You can use an Azure Blob Storage container instead of S3.
# The container must be created before starting CISO Assistant.
# export USE_AZURE=True
# export AZURE_CONTAINER=<your-container-name>          # default: ciso-assistant-container
# export AZURE_CUSTOM_DOMAIN=<your-custom-domain>       # optional, e.g., cdn.example.com
# export AZURE_LOCATION=<path-prefix>                   # optional, path prefix within the container (e.g., "media")

# Azure Authentication Option 1: Account Key
# export AZURE_ACCOUNT_NAME=<your-storage-account-name>
# export AZURE_ACCOUNT_KEY=<your-storage-account-key>

# Azure Authentication Option 2: Connection String
# export AZURE_CONNECTION_STRING=<your-connection-string>

# Azure Authentication Option 3: Managed Identity (for Azure-hosted deployments)
# Requires AZURE_ACCOUNT_NAME. The pod/VM's assigned managed identity is used automatically.
# export AZURE_ACCOUNT_NAME=<your-storage-account-name>
# export AZURE_USE_MANAGED_IDENTITY=True

# Add a second backup mailer (will be deprecated, not recommended anymore)
export EMAIL_HOST_RESCUE=<XXX>
export EMAIL_PORT_RESCUE=587
export EMAIL_HOST_USER_RESCUE=<XXX>
export EMAIL_HOST_PASSWORD_RESCUE=<XXX>
export EMAIL_USE_TLS_RESCUE=True
export EMAIL_USE_SSL_RESCUE=False

# You can define the email of the first superuser, useful for automation. A mail is sent to the superuser for password initialization
export CISO_SUPERUSER_EMAIL=<XXX>

# By default, Django secret key is generated randomly at each start of CISO Assistant. This is convenient for quick test,
# but not recommended for production, as it can break the sessions (see
# this [topic](https://stackoverflow.com/questions/15170637/effects-of-changing-djangos-secret-key) for more information).
# To set a fixed secret key, use the environment variable DJANGO_SECRET_KEY.
export DJANGO_SECRET_KEY=...

# Sandbox mode for running untrusted code (e.g. library excel files)
# WARNING: Sandboxing must be enabled in production environments.
export ENABLE_SANDBOX=True  # optional, default value is True in production enfironments (DJANGO_DEBUG=False) and False in development environments (DJANGO_DEBUG=True).

# Logging configuration
export LOG_LEVEL=INFO # optional, default value is INFO. Available options: DEBUG, INFO, WARNING, ERROR, CRITICAL
export LOG_FORMAT=plain # optional, default value is plain. Available options: json, plain
# LOG_FORMAT=json emits one JSON object per line (timestamp, level, logger, event, ...),
# which SIEMs (Splunk, Sentinel, ADX) ingest natively without custom parsing.
# Set the same LOG_FORMAT=json on the frontend container to get structured JSON
# from the SvelteKit SSR process (auth events, errors) on the same schema; the
# backend and huey worker share this setting automatically.

# Authentication options
export AUTH_TOKEN_TTL=3600 # optional, default value is 3600 seconds (60 minutes). It defines the time to live of the authentication token
export AUTH_TOKEN_AUTO_REFRESH=True # optional, default value is True. It defines if the token TTL should be refreshed automatically after each request authenticated with the token
export AUTH_TOKEN_AUTO_REFRESH_TTL=36000 # optional, default value is 36000 seconds (10 hours). It defines the time to live of the authentication token after auto refresh. You can disable it by setting it to 0.

# Evidence export of the framework report
export EVIDENCE_EXPORT_MAX_SIZE_MB=2048 # optional, default value is 2048. Total size of the files in one evidence zip; 0 disables the limit.
```

<details>
<summary>[EXPERIMENTAL] Other variable for development on Windows without WSL2</summary>

Only PostgreSQL custom variables can be configured.

Use the helper scripts documented in [`tools/.windows/README.md`](tools/.windows/README.md) for more information.

</details>


3. Install uv

Visit the uv website for instructions: <https://docs.astral.sh/uv/getting-started/installation/>

4. Move to backend and install required dependencies.

```sh
cd backend
uv sync
```

5. Recommended: Install the pre-commit hooks.

```sh
pre-commit install
```

6. If you want to setup Postgres:

- Launch one of these commands to enter in Postgres:
  - `psql as superadmin`
  - `sudo su postgres`
  - `psql`
- Create the database "ciso-assistant"
  - `create database ciso-assistant;`
- Create user "ciso-assistantuser" and grant it access
  - `create user ciso-assistantuser with password '<POSTGRES_PASSWORD>';`
  - `grant all privileges on database ciso-assistant to ciso-assistantuser;`

<details>
<summary>[EXPERIMENTAL] Setup PostgreSQL on Windows</summary>

For more information, see the documentation in [`tools/.windows/README.md`](tools/.windows/README.md).

</details>

7. If you want to setup s3 bucket:

- Choose your s3 provider or try s3 feature with miniO with this command:
  - `docker run -p 9000:9000 -p 9001:9001 -e "MINIO_ROOT_USER=XXX" -e "MINIO_ROOT_PASSWORD=XXX" quay.io/minio/minio server /data --console-address ":9001"`
- You can now check your bucket on <http://localhost:9001>
  - Fill the login with the credentials you filled on the docker run env variables
- Export in the backend directory all the env variables asked about S3
  - You can see the list above in the recommanded variables

8. Apply migrations.

```sh
uv run python manage.py migrate
```
<details>
<summary>[EXPERIMENTAL] Apply migration on Windows without WSL2</summary>

For more information, see the documentation in [`tools/.windows/README.md`](tools/.windows/README.md).

</details>

9. Create a Django superuser, that will be CISO Assistant administrator.

> If you have set a mailer and CISO_SUPERUSER_EMAIL variable, there's no need to create a Django superuser with `createsuperuser`, as it will be created automatically on first start. You should receive an email with a link to setup your password.

```sh
uv run python manage.py createsuperuser
```

<details>
<summary>[EXPERIMENTAL] Create a Django superuser on Windows without WSL2</summary>

For more information, see the documentation in [`tools/.windows/README.md`](tools/.windows/README.md).

</details>

10. Run development server.

```sh
uv run python manage.py runserver
```

<details>
<summary>[EXPERIMENTAL] How to run development server natively on Windows?</summary>

When running Django's development server natively on Windows, SvelteKit SSR can open enough concurrent API connections to hit the server's small default listen backlog. This may cause intermittent `ECONNREFUSED` / `TypeError: fetch failed` errors in the frontend.

Use the helper scripts documented in [`tools/.windows/README.md`](tools/.windows/README.md) for the native Windows development setup.

</details>

11. For Huey (tasks runner)

- prepare a mailer for testing.
- run `python manage.py run_huey -w 2 -k process` or equivalent in a separate shell.
- you can use `MAIL_DEBUG` to have mail on the console for easier debug

### Running the frontend

1. cd into the frontend directory

```shell
cd frontend
```

2. Install dependencies

```bash
npm install -g pnpm
pnpm install
```

3. Start a development server (make sure that the django app is running)

```bash
pnpm run dev
```

4. Reach the frontend on <http://localhost:5173>

> [!NOTE]
> Safari will not properly work in this setup, as it requires https for secure cookies. The simplest solution is to use Chrome or Firefox. An alternative is to use a caddy proxy. Please see the [readme file](frontend/README.md) in frontend directory for more information on this.

5. Environment variables

All variables in the frontend have handy default values.

If you move the frontend on another host, you should set the following variable: `PUBLIC_BACKEND_API_URL`. Its default value is <http://localhost:8000/api>.

The `PUBLIC_BACKEND_API_EXPOSED_URL` is necessary for proper functioning of the SSO. It points to the URL of the API as seen from the browser. It should be equal to the concatenation of `CISO_ASSISTANT_URL` (in the backend) with "/api".

When you launch "node server" instead of "pnpm run dev", you need to set the ORIGIN variable to the same value as `CISO_ASSISTANT_URL` in the backend (e.g. <http://localhost:3000>).

### Managing migrations

The migrations are tracked by version control, <https://docs.djangoproject.com/en/4.2/topics/migrations/#version-control>

For the first version of the product, it is recommended to start from a clean migration.

Note: to clean existing migrations, type:

```sh
find . -path "*/migrations/*.py" -not -name "__init__.py" -delete
find . -path "*/migrations/*.pyc"  -delete
```

After a change (or a clean), it is necessary to re-generate migration files:

```sh
uv run python manage.py makemigrations
uv run python manage.py migrate
```

These migration files should be tracked by version control.

### Test suite

To run API tests on the backend, simply type `uv run pytest` in a shell in the backend folder.

To run functional tests on the frontend, do the following actions:

- in the frontend folder, launch the following command:

```shell
tests/e2e-tests.sh
```

The goal of the test harness is to prevent any regression, i.e. all the tests shall be successful, both for backend and frontend.

## API and Swagger

- The interactive API documentation (Swagger UI) is available only in development mode.
  To enable it, set `export DJANGO_DEBUG=True` before starting the backend.
- Once the server is running, the documentation will be accessible at `<backend_endpoint>/api/schema/swagger/`,
  for example: <http://127.0.0.1:8000/api/schema/swagger/>.

To interact with the API via Swagger or directly with HTTP calls:

1. Create a Personal Access Token (PAT) from your user profile in the application.
2. Include this token in the header of subsequent requests as: `Authorization: Token <token>`

⚠️ Note: use `Token`, **not** `Bearer`.

PATs respect MFA: they are issued from an authenticated session, so an account protected by MFA stays protected. For interactive/browser flows, authentication goes through the standard login (which enforces MFA when enabled).

## Setting CISO Assistant for production

The docker-compose.yml highlights a relevant configuration for testing, with a Caddy proxy in front of the frontend. It exposes the full API, which is not yet recommended for production.

For production, the config builder can be used to generate a more hardened and tailored docker-compose.yml file, though several hardening steps are still required.

The following recommendations apply for production:
- Set `DJANGO_DEBUG=False` for security reasons.
- Pin versions to the latest production version for all images (backend, frontend, reverse proxy)
- Harden the network configuration to expose only the relevant ports, and filter the URLs to limit full API access to trusted IP ranges.
  If public API access is restricted and SSO is enabled, keep these endpoints reachable by the browser or identity provider:
  - `/api/iam/sso/redirect/`
  - `/api/accounts/saml/0/acs/`
  - `/api/accounts/saml/0/acs/finish/`
  - `/api/accounts/oidc/openid_connect/login/callback/`
  - `/api/accounts/saml/0/sls/` (only with SAML single logout enabled)
- Use non-root deployment, as explained below.
- Use a valid certificate for the reverse proxy
- If the reverse proxy is not running on the same host as the backend and frontend, use a VPN like wireguard between the nodes.
- Ensure the reverse proxy sets the `X-Forwarded-For` header (it is trusted by the login rate limiting).
- Use an encrypted volume for the database, and manage the encryption key cautiously.
- Manage secrets in environment variables instead of putting them directly in the docker-compose.yml file.

> [!NOTE]
> The frontend cannot infer the host automatically, so you need to either set the ORIGIN variable, or the `HOST_HEADER` and `PROTOCOL_HEADER` variables. Please see [the sveltekit doc](https://kit.svelte.dev/docs/adapter-node#environment-variables-origin-protocolheader-hostheader-and-port-header) on this tricky issue. Beware that this approach does not work with "pnpm run dev", which should not be a worry for production.

> [!NOTE]
> Caddy needs to receive a SNI header. Therefore, for your public URL (the one declared in `CISO_ASSISTANT_URL`), you need to use a FQDN, not an IP address, as the SNI is not transmitted by a browser if the host is an IP address. Another tricky issue!

> [!NOTE]
> The docker-compose template files are now launching the backend, huey and frontend in non-root mode. If you use an old docker-compose.yml file, it is recommended to update it. The containers are compatible with both root and non-root modes.

### Non-root docker containers

docker-compose.yml now relies on a non-root user 1001:1001, which is available in the image. Older deployments are using root user, which is still supported. To transition to non-root, use the following steps in the host:

- docker compose down
- update the docker-compose.yml file
- sudo chown -R 1001:1001 db
- docker compose up -d

## Supported languages 🌐

[![Translation progress](https://intuitem.github.io/metrics/i18n/progress.svg)](https://intuitem.github.io/metrics/i18n/)

Reference is `en.json`; coverage = share of reference keys present in each locale file. Auto-refreshed daily — full breakdown at the [dashboard](https://intuitem.github.io/metrics/i18n/).

## Contributors 🤝

<a href="https://github.com/intuitem/ciso-assistant-community/graphs/contributors">
  <img src="https://contrib.rocks/image?repo=intuitem/ciso-assistant-community&columns=9" />
</a>

## Built With 💜

- [Caddy](https://caddyserver.com) - The coolest reverse Proxy
- [Django](https://www.djangoproject.com/) - Python Web Development Framework
- [Django REST Framework](https://www.django-rest-framework.org/) - Toolkit for building Web APIs
- [django-allauth](https://allauth.org/) - Authentication, MFA and SSO
- [Docker](https://www.docker.com/) - Container Engine
- [eCharts](https://echarts.apache.org) - Charting library
- [Font Awesome](https://fontawesome.com) - Icons
- [Gitbook](https://www.gitbook.com) - Documentation platform
- [Gunicorn](https://gunicorn.org/) - Python WSGI HTTP Server for UNIX
- [Huey](https://huey.readthedocs.io/en/latest/) - A lightweight task queue
- [inlang](https://inlang.com/) - The ecosystem to globalize your software
- [PostgreSQL](https://www.postgresql.org/) - Open Source RDBMS
- [Qdrant](https://qdrant.tech) - Vector database powering the AI features
- [Sentence Transformers](https://sbert.net) - Embeddings for semantic search
- [Skeleton](https://www.skeleton.dev) - UI toolkit for Svelte and Tailwind
- [SQLite](https://www.sqlite.org/index.html) - Open Source RDBMS
- [Svelte](https://svelte.dev) & [SvelteKit](https://svelte.dev/docs/kit) - Frontend Framework
- [Svelte Flow](https://svelteflow.dev) - Node-based graph editors
- [Tailwind CSS](https://tailwindcss.com) - Utility-first CSS framework
- [Typst](https://typst.app) - The new foundation for documents
- [unovis](https://unovis.dev) - Complementary charting library
- [Vite](https://vite.dev) - Frontend build tool
- [WeasyPrint](https://weasyprint.org/) - HTML to PDF rendering

## Security

Great care has been taken to follow security best practices. Please report any issue to <security@intuitem.com>.

## License

This repository contains the source code for both the Open Source edition of CISO Assistant (Community Edition), released under the AGPL v3, as well as the commercial edition of CISO Assistant (Pro and Enterprise Editions), released under the intuitem Commercial Software License. This mono-repository approach is adopted for simplicity.

All the files within the top-level "enterprise" directory are released under the intuitem Commercial Software License.

All the files outside the top-level "enterprise" directory are released under the [AGPLv3](https://choosealicense.com/licenses/agpl-3.0/).

See [LICENSE.md](./LICENSE.md) for details. For more details about the commercial editions, you can reach us on <contact@intuitem.com>.

Unless otherwise noted, all files are © intuitem.

## Activity

[![Project activity](https://intuitem.github.io/metrics/activity/activity.svg)](https://intuitem.github.io/metrics/activity/)
