# Assets

An **asset** is anything of value worth protecting. Assets are first-class objects in CISO Assistant, decoupled from any specific risk study or audit, so the same asset can participate in many analyses without being duplicated.

Assets are always defined by the organisation and can be attached to the global domain or to a specific domain.

## Mental model

```mermaid
graph LR
  D[Domain] -->|scopes| A[Asset]
  A -->|supports| A
  RS[Risk scenario] -->|impacts| A
  V[Vulnerability] -->|affects| A
  I[Incident] -->|affects| A
  BIA -->|assesses| A
```

The asset is a hub other surfaces point at: risk scenarios impact it, vulnerabilities affect it, incidents affect it, and a Business Impact Analysis assesses it (through an intermediate `AssetAssessment` row, one per asset in the BIA). The `supports` self-loop captures the primary/support hierarchy — a support asset is recorded as a child of its primary parent through `parent_assets`.

| User-facing | Internal | Notes |
|---|---|---|
| Asset | `Asset` | First-class; primary vs support via `type` |
| Domain | `Folder` | Required; drives IAM scoping |
| Risk scenario | `RiskScenario` | Lives inside a `RiskAssessment` |
| Vulnerability | `Vulnerability` | First-class |
| Incident | `Incident` | First-class |
| BIA | `BusinessImpactAnalysis` | Bridges to assets via `AssetAssessment` |

## Primary vs supporting assets

- **Primary assets** are core resources directly contributing to the organisation's main objectives — business processes, data, intellectual property.
- **Supporting assets** indirectly aid primary functions — IT systems, services, locations, people.

The distinction matters for risk work: scenarios typically express _what can happen to a primary asset_ via _which supporting assets are involved_.

<figure><img src="../.gitbook/assets/assets-list.png" alt=""><figcaption><p>Primary and supporting assets in one list, separated by the Type column</p></figcaption></figure>

Tick **Crown jewel** on the few assets your organisation can least afford to lose, then filter the list on it. It is only a marker: it changes no score and no security tier.

## Lifecycle

An asset's **Lifecycle** says where it stands: _Planned_, _Implementing_, _Active_, _Phasing out_, _Retired_ or _Archived_. It is optional, and shows as a column and a filter on the assets list, so a review can leave retired assets aside or chase the ones being phased out. To move several assets at once, select them and use **Change lifecycle** in the batch actions.

The stages are a [terminology](terminology.md) (`asset.lifecycle_stage`): rename them, hide some, or add your own. The lifecycle is carried by the [data import](../configuration/data-import.md#assets) (`lifecycle_stage` column; only visible stages are recognised, so make a hidden stage visible before importing assets that use it) and by [domain export/import](../features/domain-export-import.md).

## Related

- [Asset classes](asset-classes.md)
- [Risk assessments](risk-assessments.md)
- [Vocabulary → Asset](../introduction/vocabulary.md)
