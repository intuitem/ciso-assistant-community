# Metrics

### Expected outcome

* create your metrics in one form, from a library definition or from scratch
* record their values for each period, or compute them from other metrics
* create dashboards with builtin and custom metrics

## Mental model

```mermaid
graph LR
  MD[Metric definition] -->|instantiated as| MI[Metric instance]
  D[Domain] -->|scopes| MI
  MI -->|samples| MS[Sample]
  DB[Dashboard] -->|comprises| W[Widget]
  W -.->|reads| MI
  W -.->|reads| BMS[Builtin sample]
```

A metric definition is the catalog template — qualitative (level) or quantitative (number with unit) — and can be shipped via a library. Each instance scopes one definition to a domain and carries the operational fields: owner, target value, collection frequency (auto-stale logic kicks in when the latest sample exceeds the cadence + grace period). Samples are the values recorded against an instance; a metric with a collection frequency records one value per period (month, quarter, week…), and a new value for a period replaces the previous one. The definition also holds how a value reads: its direction (higher is better, lower is better, or none) and the decimals it is shown with. You rarely create a definition by hand: the [metric form](../features/metrics/creating-a-metric.md) creates it with the metric. Dashboards are independent of the metrology pipeline: they comprise widgets, and each widget either reads a custom metric instance, pulls from a **builtin sample** (a system-computed daily snapshot attached generically to any tracked object — assets, audits, projects, incidents, etc.), or just displays free text.

| User-facing | Internal | Notes |
|---|---|---|
| Metric definition | `MetricDefinition` | Catalog template; optional `library` FK |
| Metric instance | `MetricInstance` | One definition × one domain |
| Sample | `CustomMetricSample` | A recorded value on an instance, for a period when the instance has a frequency |
| Builtin sample | `BuiltinMetricSample` | System-computed; daily; `ContentType` GFK to any object |
| Dashboard | `Dashboard` | Container |
| Widget | `DashboardWidget` | KPI / donut / pie / bar / line / area / gauge / sparkline / table / text |

***

## Metric definitions

Consider metric definition as a template of your metric. It serves as the guideline of the actual metric instance that you will track accross your domains.

### Importing definitions

#### 1. Introduction

You will learn how to import off-the-shelf metrics definitions on CISO Assistant.

![Introduction](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2FvTb9cHNSPqash2GGUZdeys%2F8Q3gdFyrUPF4skriW4JL7M_doc.png?alt=media\&token=11940028-5485-4889-87b7-01257a9ae71b)

#### 2. Open Metric Definitions

Click "Metric definitions".

![Open Metric Definitions](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2FvTb9cHNSPqash2GGUZdeys%2FhoqCSfxdDNPGFAJfuQKuYJ_doc.png?alt=media\&token=32b9f469-998f-436e-a68f-2f2f63a2c7ef)

#### 3. Click import

Click here to proceed to the next menu.

![Click import](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2FvTb9cHNSPqash2GGUZdeys%2FvcwEUhbs8ZrAacw8QJgFMU_doc.png?alt=media\&token=796e72b7-a370-480e-9155-cf9c73a50e8e)

#### 4. Import the library matching your criteria

You can also preview the content before importing it.

![Import the library matching your criteria](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2FvTb9cHNSPqash2GGUZdeys%2F9TmRRuzyLXwZxEYvXfTakF_doc.png?alt=media\&token=25d4a3b1-11fb-45f8-a836-75eec79c783a)

#### 5. Return to Metric Definitions

Click "Metric definitions" to revisit the main metrics page.

![Return to Metric Definitions](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2FvTb9cHNSPqash2GGUZdeys%2F4wTQWHiwwYZoU6xvvinm9t_doc.png?alt=media\&token=bc756aa3-f19a-4bb3-a890-6cd0513f877f)

#### 6. Look for the metric definition you want

Click "Search..." to begin finding specific metrics.

![Look for the metric definition you want](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2FvTb9cHNSPqash2GGUZdeys%2F4PceckBSLsN6G5GJsgz1gH_doc.png?alt=media\&token=90b71177-1ed2-4f65-9775-622fa064fcd7)

#### 7. Select The Specific Metric

You can now instantiate this metric as you see fit for your domains.

![Select The Specific Metric](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2FvTb9cHNSPqash2GGUZdeys%2F11dAiGvXZQ1oazVXaVYEKj_doc.png?alt=media\&token=f8d96903-dfeb-41e4-a7e8-3dcae9d05990)

You can now instantiate this metric as needed across your domains. Keep in mind that you can also create your own metric definition directly without going through the library.

### Creating a definition

Metrics can be quantitative (number with unit) or qualitative (choices):

<figure><img src="../.gitbook/assets/image (51).png" alt=""><figcaption><p>Quantitative metric</p></figcaption></figure>

You can add your options during declaration or afterward:

<figure><img src="../.gitbook/assets/image (52).png" alt=""><figcaption><p>Qualitative metric</p></figcaption></figure>

The "higher is better" setting is used to indicate if the trend is a good thing or not.

***

## Metric instance

The metric instance is the projection of the definition to a specific domain and it's _what you'll be tracking_.&#x20;

<figure><img src="../.gitbook/assets/image (53).png" alt=""><figcaption></figcaption></figure>

Parameters:

* Metric definition (it will inherit its settings)
* Domain: the scope of this metric
* Status: lifecycle of the metric. The application toggles **Stale** by itself: the value shown is from an earlier period than the last one due
* Collection frequency: how often a value is expected, one per calendar period: day, week, month, quarter or year
* Grace (days): how long after a period ends its value may still be recorded in time. When the grace ends without it, the metric turns stale. By default 1 day for a daily metric, 2 for a weekly one, 5 for a monthly one, 15 for a quarterly one and 31 for a yearly one. A metric collected hourly or every 15 minutes has no grace: it turns stale 2 hours or 15 minutes after its last value
* Target value: expected target of this metric for this specific domain. This is handy as you can have different targets of the same metric definition according to the domain.
* Assigned to: actor responsible for the metric instance and its updates.

### Tracking a metric across domains

The **Tracking** tab of a metric definition shows who recorded what: one row per domain, one column per period. Open it from the definition, from the **Tracking** column of the metric lists, from **Track across domains** on a metric, or from the table icon of a dashboard widget.

* **Late** says a period's value was not recorded before its grace ended. A value entered afterwards stays marked as recorded late. It is not the same as **Stale**, which describes the metric: a period left empty stays late even once a newer value is recorded, and the metric is no longer stale. Late is worked out from the metric's current frequency and grace, so changing them also changes how past periods read. The metric lists show where each metric stands for the last period that ended. When the grace is as long as the period, as for a daily metric by default, that value cannot be late yet, so the list also shows the metric as late when the last period already due is empty.
* **Outside the usual range** marks a value that moves much more than this metric usually does from one period to the next. It needs at least five earlier values, and is checked at the metric's own frequency. The same check runs while a value is typed: it is a hint, and the value can still be saved.
* Domains under the definition's own that do not measure it yet are listed as **Not deployed**.

Only the domains and metrics you can read are shown. If you can read a metric but not its recorded values, you see that a value was recorded, and whether it came in time when one was expected, but not the value itself. Metrics collected hourly or every 15 minutes, and computed metrics, are never late.

### Measuring an applied control

A metric instance can be linked to the [applied controls](applied-controls.md) it measures: _Percentage of endpoints with EDR_ for the EDR deployment control, _Mean time to patch_ for the patch management one. The link is many-to-many, so one metric can measure several controls and a control can have several metrics.

Set it from the applied control's detail page, on its **Metrics Instances** tab: create a new metric instance already linked to the control, or select existing ones. The tab then lists how the control is measured, next to its evidences and other links.

## Metric sample

This is the actual data of the metric instance on a given timestamp.&#x20;

<figure><img src="../.gitbook/assets/image (54).png" alt=""><figcaption></figcaption></figure>

Keep in mind that you can add the data manually or through all the supported integrations (API, n8n, etc.). Note that data cannot be in the future.

## Computed metrics

A computed metric is an instance whose samples come from a formula rather than from people or integrations: a training coverage from the employees trained and the headcount, a click rate from the clicks and the people tested, a status level from a threshold on either. Nobody types its numbers in; the application computes them on the instance's collection frequency, and on demand with **Refresh now**.

```mermaid
graph LR
  A[Metric instance] -->|input| C[Computed metric]
  B[Metric instance] -->|input| C
  C -->|samples, period by period| S[Sample]
```

* **Start from the metrics you track.** Pick metric instances, write a formula, name the result: the application creates the instance and its definition. See [Create a computed metric](../features/metrics/creating.md), or follow [Creating your first computed metric](../guides/first-computed-metric.md).
* **The formula runs once per period.** The instance's collection frequency cuts time into calendar periods, and each input contributes its latest sample in the period. The series is complete from the start and follows corrections to its inputs. See the [Formula reference](../features/metrics/formulas.md).
* **The result is a number or a level.** A level metric returns one of an ordered list of texts, such as *On track* and *Behind*.
* **The formula lives on the definition.** The application creates the definition with the metric, or reuses an identical one, and the formula reads exactly the instances you picked. Editing it never changes another metric. See [Edit a formula](../features/metrics/editing.md).
* **The domain holds what the formula reads.** A computed metric lives in a domain holding every metric it reads, and its value is the same for everyone allowed to see it.

All of it is described in [Computed metrics](../features/metrics/README.md).

## Dashboards

Dashboards are the visual representation of the metrics and support:

* custom metrics instance (multiple charts)
* built-in metrics (multiple charts)
* markdown text widget

<figure><img src="../.gitbook/assets/image (56).png" alt=""><figcaption></figcaption></figure>

In edit mode, you can add different widgets, place and resize them as you see fit:

<br>

<figure><img src="../.gitbook/assets/image (57).png" alt=""><figcaption></figcaption></figure>

Once done, you can go back to view mode to see the result:

<figure><img src="../.gitbook/assets/image (58).png" alt=""><figcaption></figcaption></figure>

In addition to the custom metrics for your internal KPI and KRI, you can also include some of the built-in metrics tracked by the platform:\
\
![](<../.gitbook/assets/image (59).png>)

Those are updated on each change of your data and tracked as daily metrics.
