# CISO Assistant Data Model

## Entity-relationship diagram

### IAM

```mermaid
erDiagram

    ACTOR }o--o{ RISK_SCENARIO : owns
    ACTOR }o--o{ APPLIED_CONTROL : owns
    ACTOR }o--o{ ASSET : owns
    ACTOR }o--o{ SECURITY_EXCEPTION : owns
    USER |o--o{ SECURITY_EXCEPTION : approves
    ACTOR |o--o| USER : is

    USER_GROUP      }o--o{ USER      : contains
    ROLE            }o--|{ PERMISSION: contains
    ROLE_ASSIGNMENT }o--o| USER_GROUP: contains
    ROLE_ASSIGNMENT }o--o| USER      : contains
    ROLE_ASSIGNMENT }o--|| FOLDER    : contains
    ROLE_ASSIGNMENT }o--o{ FOLDER    : applies_to
    ROLE_ASSIGNMENT }o--|| ROLE      : contains

    USER {
        string  email
        boolean keep_local_login
    }

    USER_GROUP {
        string name
    }

    SSO_SETTINGS {
        boolean is_enabled
        boolean force_sso
        string  provider
        string  provider_id
        string  provider_name
        string  client_id
        string  secret
        string  key
        json    settings
    }

```

Objects are owned by actors, not directly by users: an actor stands for a user, a team or an entity (see [Asset / Actors evolution](#asset--actors-evolution)).

### Folder organization

```mermaid
erDiagram

    ROOT_FOLDER           ||--o{ DOMAIN                      : contains
    DOMAIN                ||--o{ PERIMETER                   : contains
    DOMAIN                ||--o{ PROJECT                     : contains
    DOMAIN                ||--o{ ENCLAVE                     : contains
    DOMAIN                ||--o{ FINDINGS_ASSESSMENT         : contains
    DOMAIN                ||--o{ FINDING                     : contains
    ROOT_FOLDER           ||--o{ FRAMEWORK                   : contains
    ROOT_FOLDER           ||--o{ STORED_LIBRARY              : contains
    ROOT_FOLDER           ||--o{ LOADED_LIBRARY              : contains
    ROOT_FOLDER           ||--o{ USER                        : contains
    ROOT_FOLDER_OR_DOMAIN ||--o{ USER_GROUP                  : contains
    ROOT_FOLDER           ||--o{ ROLE                        : contains
    ROOT_FOLDER           ||--o{ ROLE_ASSIGNMENT             : contains
    ROOT_FOLDER           ||--o{ FILTERING_LABEL             : contains
    ROOT_FOLDER_OR_DOMAIN ||--o{ EVIDENCE                    : contains
    ROOT_FOLDER_OR_DOMAIN ||--o{ REFERENCE_CONTROL           : contains
    ROOT_FOLDER_OR_DOMAIN ||--o{ APPLIED_CONTROL             : contains
    ROOT_FOLDER_OR_DOMAIN ||--o{ RISK_ACCEPTANCE             : contains
    ROOT_FOLDER_OR_DOMAIN ||--o{ ASSET                       : contains
    ROOT_FOLDER_OR_DOMAIN ||--o{ THREAT                      : contains
    ROOT_FOLDER_OR_DOMAIN ||--o{ VULNERABILITY               : contains
    ROOT_FOLDER_OR_DOMAIN ||--o{ COMPLIANCE_ASSESSMENT       : contains
    ROOT_FOLDER_OR_DOMAIN ||--o{ RISK_ASSESSMENT             : contains
    ROOT_FOLDER_OR_DOMAIN ||--o{ INCIDENT                    : contains
    ROOT_FOLDER_OR_DOMAIN ||--o{ TIMELINE_ENTRY              : contains

    DOMAIN {
        string ref_id
        string name
        string description
    }

```

### Library model

```mermaid
erDiagram

    LOADED_LIBRARY      |o--o{ REFERENCE_CONTROL        : contains
    LOADED_LIBRARY      |o--o{ THREAT                   : contains
    LOADED_LIBRARY      ||--o{ FRAMEWORK                : contains
    LOADED_LIBRARY      ||--o{ RISK_MATRIX              : contains
    LOADED_LIBRARY      ||--o{ REQUIREMENT_MAPPING_SET : contains
    LOADED_LIBRARY      }o--o{ LOADED_LIBRARY           : depends_on

```

### Project management model

```mermaid
erDiagram

    PROJECT            |o--o{ PROJECT         : contains
    ACTOR              |o--o{ PROJECT         : owns
    ACTOR              |o--o{ PROJECT         : sponsors
    GENERIC_COLLECTION |o--o{ PROJECT         : is_linked_to
    GENERIC_COLLECTION ||--o{ COLLECTION_ITEM : contains

    PROJECT {
        string      ref_id
        string      name
        string      description
        string      kind
        terminology status
        terminology health
        int         priority
        date        start_date
        date        end_date
    }
```

### General data model

```mermaid
erDiagram

    VALIDATION_FLOW              }o--o{ COMPLIANCE_ASSESSMENT : validates
    VALIDATION_FLOW              }o--o{ RISK_ASSESSMENT       : validates
    REQUIREMENT_NODE             }o--o{ REFERENCE_CONTROL     : leverages
    COMPLIANCE_ASSESSMENT        }o--|| FRAMEWORK             : is_based_on
    COMPLIANCE_ASSESSMENT        ||--o{ REQUIREMENT_ASSESSMENT: contains
    COMPLIANCE_ASSESSMENT        }o--o{ ASSET                 : relates_to
    COMPLIANCE_ASSESSMENT        }o--o{ EVIDENCE              : contains
    APPLIED_CONTROL              }o--o{ EVIDENCE              : is_proved_by
    EVIDENCE                     ||--o{ EVIDENCE_REVISION     : has
    FRAMEWORK                    ||--o{ REQUIREMENT_NODE      : contains
    REQUIREMENT_NODE             ||--o{ QUESTION              : asks
    QUESTION                     ||--o{ QUESTION_CHOICE       : proposes
    REQUIREMENT_ASSESSMENT       }o--|| REQUIREMENT_NODE      : implements
    REQUIREMENT_ASSESSMENT       ||--o{ ANSWER                : contains
    ANSWER                       }o--|| QUESTION              : answers
    ANSWER                       }o--o{ QUESTION_CHOICE       : selects
    REQUIREMENT_ASSESSMENT       }o--o{ APPLIED_CONTROL       : is_answered_by
    REQUIREMENT_ASSESSMENT       }o--o{ EVIDENCE              : is_proved_by
    APPLIED_CONTROL              }o--o| REFERENCE_CONTROL     : implements
    REQUIREMENT_NODE             }o--o{ THREAT                : addresses
    RISK_ASSESSMENT              }o--|| RISK_MATRIX           : applies
    RISK_ASSESSMENT              ||--o{ RISK_SCENARIO         : contains
    RISK_SCENARIO                }o--o{ APPLIED_CONTROL       : is_mitigated_by
    RISK_SCENARIO                }o--o{ APPLIED_CONTROL       : is_already_covered_by
    RISK_SCENARIO                }o--o{ THREAT                : derives_from
    RISK_SCENARIO                }o--o{ ASSET                 : threatens
    RISK_SCENARIO                }o--o{ QUALIFICATION         : bears
    RISK_ACCEPTANCE              }o--o{ RISK_SCENARIO         : covers
    USER                         |o--o{ RISK_ACCEPTANCE       : approves
    RISK_SCENARIO                }o--o{ VULNERABILITY         : exploits
    VULNERABILITY                }o--o{ APPLIED_CONTROL       : is_fixed_by
    VULNERABILITY                }o--o{ SECURITY_ADVISORY     : references
    ACTOR                        }o--o{ RISK_SCENARIO         : owns
    ACTOR                        }o--o{ APPLIED_CONTROL       : owns
    ACTOR                        }o--o{ ASSET                 : owns
    ACTOR                        }o--o{ INCIDENT              : owns
    ASSET                        }o--o{ ASSET                 : has_parent
    PERIMETER                    |o--o{ COMPLIANCE_ASSESSMENT : contains
    PERIMETER                    |o--o{ RISK_ASSESSMENT       : contains
    SECURITY_EXCEPTION           }o--o{ VULNERABILITY         : concerns
    SECURITY_EXCEPTION           }o--o{ REQUIREMENT_ASSESSMENT: concerns
    SECURITY_EXCEPTION           }o--o{ ASSET                 : concerns
    SECURITY_EXCEPTION           }o--o{ RISK_SCENARIO         : concerns
    SECURITY_EXCEPTION           }o--o{ APPLIED_CONTROL       : concerns
    FINDINGS_ASSESSMENT          |o--o{ FINDING               : contains
    PERIMETER                    |o--o{ FINDINGS_ASSESSMENT   : contains
    ACTOR                        }o--o{ FINDINGS_ASSESSMENT   : authors
    FINDING                      }o--o{ VULNERABILITY         : relates
    FINDING                      }o--o{ REFERENCE_CONTROL     : is_mitigated_by
    FINDING                      }o--o{ APPLIED_CONTROL       : is_mitigated_by
    ACTOR                        }o--o{ FINDING               : owns
    INCIDENT                     ||--o{ TIMELINE_ENTRY        : contains
    INCIDENT                     }o--o{ ASSET                 : impacts
    INCIDENT                     }o--o{ THREAT                : relates
    INCIDENT                     }o--o{ QUALIFICATION         : impacts

    FRAMEWORK {
        string  urn
        string  locale
        string  ref_id
        string  name
        string  description
        string  annotation
        string  provider
        json    translations

        json    implementation_groups_definition
        int     min_score
        int     max_score
        json    scores_definition
        string  result_aggregation
        boolean score_scale_locked
        string  score_calculation_method
        boolean anchor_na_to_target
        float   target_score
    }

    COMPLIANCE_ASSESSMENT {
        string      ref_id
        string      name
        string      description

        string      version
        date        eta
        date        due_date
        string      status
        actor[]     authors
        actor[]     reviewers
        string      observation
        boolean     is_locked

        string[]    selected_implementation_groups
        string      score_scale_preset
        int         min_score
        int         max_score
        json        scores_definition
        string      score_calculation_method
        float       target_score
    }

    RISK_ASSESSMENT {
        string      ref_id
        string      name
        string      description

        string      version
        date        eta
        date        due_date
        string      status
        actor[]     authors
        actor[]     reviewers
        string      observation
        boolean     is_locked
        int         risk_tolerance
    }

    PERIMETER {
        string ref_id
        string name
        string description
        string lc_status
    }

    THREAT {
        string  urn
        string  locale
        string  ref_id
        string  name
        string  description
        string  annotation
        string  provider
        json    translations
    }

    REQUIREMENT_NODE {
        string  urn
        string  locale
        string  ref_id
        string  name
        string  description
        string  annotation
        string  provider
        json    translations

        urn     parent_urn
        int     order_id
        json    implementation_groups
        boolean assessable
        string  typical_evidence
        int     weight
        string  importance
    }

    REFERENCE_CONTROL {
        string  urn
        string  locale
        string  ref_id
        string  name
        string  description
        string  annotation
        string  provider
        json    translations

        string  category
        string  csf_function
    }

    APPLIED_CONTROL {
        string   ref_id
        string   name
        string   description

        string   category
        string   csf_function
        string   status
        int      priority
        date     start_date
        date     eta
        date     expiry_date
        string   link
        string   effort
        int      control_impact
        json     cost
        int      progress_field
        string   observation
    }

    VULNERABILITY {
        string  ref_id
        string  name
        string  description
        string  status
        int     severity
    }

    SECURITY_EXCEPTION {
        string  ref_id
        string  name
        string  description
        string  status
        int     severity
        date    expiration_date
    }


    REQUIREMENT_ASSESSMENT {
        string status
        string observation
        date   eta
        date   due_date
        int    score
        int    documentation_score
        bool   is_scored
        bool   is_score_overridden
        string result
        string extended_result
        json   mapping_inference
        bool   selected
        string review_state
        string respondent_alignment
    }

    QUESTION {
        string urn
        string ref_id
        string text
        string type
        json   depends_on
        int    order
        int    weight
    }

    QUESTION_CHOICE {
        string urn
        string ref_id
        string value
        int    add_score
        string compute_result
        json   select_implementation_groups
    }

    ANSWER {
        json value
    }

    EVIDENCE {
        string    ref_id
        string    name
        string    description
        string    status
        date      expiry_date
    }

    EVIDENCE_REVISION {
        int       version
        FileField attachment
        url       link
        string    observation
        string    review_status
    }

    RISK_MATRIX {
        string  urn
        string  locale
        string  ref_id
        string  name
        string  description
        string  annotation
        string  provider
        json    translations

        json    json_definition
    }

    ASSET {
        string ref_id
        string name
        string description
        string business_value
        string type
        url    reference_link
        json   security_objectives
        json   disaster_recovery_objectives
               %% contains rto, rpo, mtd, ...
        json   security_capabilities
        json   recovery_capabilities
    }

    RISK_SCENARIO {
        string ref_id
        string name
        string description

        string treatment
        string existing_controls
        int    inherent_proba
        int    inherent_impact
        int    inherent_level
        int    current_proba
        int    current_impact
        int    current_level
        int    residual_proba
        int    residual_impact
        int    residual_level
        int    strength_of_knowledge
        string justification
        date   target_treatment_date
    }

    RISK_ACCEPTANCE {
        string ref_id
        string name
        string description

        string state
        string justification
        date   expiry_date
    }

    VALIDATION_FLOW {
        string ref_id
        string status
        string request_notes
        date   validation_deadline
    }

    QUALIFICATION {
        string name
        string description
        json   translations
        int    order
        bool   builtin
        bool   is_visible
    }

    FINDINGS_ASSESSMENT  {
        string      ref_id
        string      name
        string      description

        string      version
        date        eta
        date        due_date
        string      status
        actor[]     authors
        actor[]     reviewers
        string      observation

        string      category
    }

    FINDING {
        string ref_id
        string name
        string description
        int    severity
        string status
    }

    INCIDENT {
        string ref_id
        string name
        string description
        int    severity
        string status
    }

    TIMELINE_ENTRY {
        string   entry
        string   entry_type
        string   observation
        datetime timestamp
    }


```

### Requirement mappings

```mermaid
erDiagram
    REQUIREMENT_MAPPING_SET   }o--|| FRAMEWORK           : source_framework
    REQUIREMENT_MAPPING_SET   }o--|| FRAMEWORK           : target_framework
    REQUIREMENT_MAPPING_SET   ||--o{ REQUIREMENT_MAPPING : contains
    REQUIREMENT_MAPPING       }o--|| REQUIREMENT_NODE    : source_requirement
    REQUIREMENT_MAPPING       }o--|| REQUIREMENT_NODE    : target_requirement

    REQUIREMENT_MAPPING_SET {
        string  urn
        string  ref_id
        string  name
        string  description
        string  annotation
        string  provider
        json    translations
    }

    REQUIREMENT_MAPPING {
        string  relationship
        string  rationale
        int     strength_of_relationship
        string  annotation
    }

```

### Filtering labels

Most user-defined objects can be linked to user-defined filtering labels. Labels are simple strings with no blank, matching the regex `^[\w-]{1,36}$`.

Labels are attached to the root folder. They can be read by everyone, added by any contributor, and modified or deleted only by global administrators.

```mermaid
erDiagram
    ANY_USER_DEFINED_OBJECT   }o--o{ FILTERING_LABEL : has_label

    FILTERING_LABEL {
        string  label
    }
```

In all views and analytics, a filter on label shall be displayed.

Note: filtering labels are attached to the models that use `FilteringLabelMixin` (about forty of them), among which assets, applied controls, evidences, vulnerabilities, findings, threats, reference controls, incidents, task templates, and the compliance, risk and findings assessments.

## Global fields

All models have the following fields:

- created_at: the date when the object has been created.
- updated_at: the date when the object has been last modified.

## Project management, perimeters and domains

### Domains

The domain is the fundamental perimeter for access control. All objects, in particular domains, within a domain, have consistent access rights. If this granularity is not sufficient, the entity shall define new domains.

Note: the IAM model is based on folders. A folder has a type among:

- ROOT: the root folder, which is also called "global domain".
- DOMAIN: a user-defined domain.
- ENCLAVE: an invisible folder used to confine the actions of a third party.
- PERSONAL: a folder created for a single user, under a parent folder chosen in the global settings.

### Perimeters

Inside a domain, assessments can be grouped in perimeters, with no impact on access control.
The perimeter has the following fields:

- ref_id
- name
- description
- lc_status (life-cycle status): --/Design/Development/Production/End of life/Dropped
- default_assignee: the actors who answer for the perimeter by default (used by campaigns)

The domain of an assessment follows its perimeter: when the perimeter of an assessment is changed, the assessment moves to the domain of the perimeter, and an assessment created without a domain, or in the global domain, lands in the domain of its perimeter. An assessment created with another domain than the one of its perimeter is not refused.

Note: perimeters were previously named "projects", but this was misleading.

### Projects

Projects are defined by the entity using CISO Assistant, in the `pmbok` application. Projects are organized hierarchically, each project can have a parent (`parent_project`), but loops are not allowed.

Projects have the following fields:

- ref_id (ex internal reference)
- Name
- Description
- Kind: Portfolio/Program/Project
- Status: a terminology (`project.status`), preloaded with Draft/Initiated/Planning/In Progress/On Hold/Closing/Closed/Cancelled
- Health: a terminology (`project.health`), preloaded with Green/Amber/Red
- Owner and sponsor (actors)
- Priority, dates (start_date, end_date, eta, closed_at), progress, budget, and free-text charter fields (purpose, objectives, deliverables, ...)

Assessments are not attached to a project by a foreign key. A project can be linked to a generic collection (`linked_collection`), and a generic collection gathers items of several types: compliance assessments, risk assessments, quantitative risk studies, EBIOS RM studies, entity assessments, findings assessments, business impact analyses, evidences, documents, security exceptions, policies and applied controls.

Not implemented: the categories Initiative and Activity specified initially.

Here is an example of a project management structure:

```mermaid
flowchart TB

PF1[portfolio 1] --> PF1A[portfolio 1A]
PF1[portfolio 1] --> PF1B[portfolio 1B]
PF1[portfolio 1] --> PJ4[Project 4]
PF2[portfolio 2] --> PJ8[Project 8]
PF2[portfolio 2] --> PJ6[Project 6]
PF1A --> PG1[Program 1]
PF1A --> PG2[Program 2]
PF1B --> PJ1[Project 1]
PG1 --> PJ2[Project 2]
PG2 --> PJ3[Project 3]
PG2 --> PJ9[Project 9]
PJ4 --> PJ5[Project 5]
PJ7[Project 7]
```

## Qualifications

Qualifications are qualities/objectives that can be used to qualify risk scenarios or to set security objectives to primary assets. Some of them are hardcoded, but in the PRO version the administrator can define additional values and rename existing ones.

Qualifications are not a dedicated model: they are `Terminology` rows whose `field_path` is `qualifications`. A terminology has a name, a description, a translations JSON, an order, a color (`hexcolor`), a `builtin` flag and an `is_visible` flag. In the diagrams of this document, QUALIFICATION stands for such a row.

The following values are preloaded:

| name                                 | usable as security objective |
| ------------------------------------ | ---------------------------- |
| confidentiality                      | yes                          |
| integrity                            | yes                          |
| availability                         | yes                          |
| proof                                | yes                          |
| authenticity                         | yes                          |
| privacy                              | yes                          |
| safety                               | yes                          |
| reputation                           |                              |
| operational                          |                              |
| legal                                |                              |
| financial                            |                              |
| governance                           |                              |
| missions_and_organizational_services |                              |
| human                                |                              |
| material                             |                              |
| environmental                        |                              |
| image                                |                              |
| trust                                |                              |

The qualifications that can be used to set security objectives to primary assets are fixed in code (`Asset.DEFAULT_SECURITY_OBJECTIVES`).

Not implemented: the abbreviation, the separate orders for qualifications and for security objectives (`q_order`, `so_order`), the URN (meant to enable updates with a library and to facilitate export/import between instances), and an order that changes with the translation (to transform CIAP in English into DICP in French).

## Assets, security and disaster recovery objectives

Assets are context objects defined by the entity using CISO Assistant. They are optional, assessments can be done without using them.

Assets are of type primary or supporting. A primary asset has no parent, a supporting asset can have parent assets (primary or supporting), but not itself.

The following disaster recovery objectives (measured in seconds) can be defined on assets:

| Abbreviation | Name                       | Description |
| ------------ | -------------------------- | ----------- |
| RTO          | Recovery Time Objective    | ...         |
| RPO          | Recovery Point Objective   | ...         |
| MTD          | Maximum Tolerable Downtime | ...         |

Assets have security objectives. Security objectives are specific goals or requirements that an organization, system, or process aims to achieve in order to ensure its security and protect its primary assets. They are a subset of qualifications.

Security objectives are measured using a specific scale. For now, the following scales are defined:

- 0-3: coded as 0-3
- 1-3: coded as 0-2
- 1-4: coded as 0-3
- 0-4: coded as 0-4
- 1-5: coded as 0-4
- FIPS-199: coded as 0-3

There is a correspondence between the 0-3, 1-3, 1-4, 0-4, 1-5 and FIPS-199 scales (called "discrete scales"):

| scale    | internal value | scale value |
| -------- | -------------- | ----------- |
| 0-3      | 0              | 0           |
| 0-3      | 1              | 1           |
| 0-3      | 2              | 2           |
| 0-3      | 3              | 3           |
| 0-3      | 4              | 3           |
| 1-3      | 0              | 1           |
| 1-3      | 1              | 2           |
| 1-3      | 2              | 3           |
| 1-3      | 3              | 3           |
| 1-3      | 4              | 3           |
| 1-4      | 0              | 1           |
| 1-4      | 1              | 2           |
| 1-4      | 2              | 3           |
| 1-4      | 3              | 4           |
| 1-4      | 4              | 4           |
| FIPS-199 | 0              | low         |
| FIPS-199 | 1              | moderate    |
| FIPS-199 | 2              | moderate    |
| FIPS-199 | 3              | high        |
| FIPS-199 | 4              | high        |
| 0-4      | 0              | 0           |
| 0-4      | 1              | 1           |
| 0-4      | 2              | 2           |
| 0-4      | 3              | 3           |
| 0-4      | 4              | 4           |
| 1-5      | 0              | 1           |
| 1-5      | 1              | 2           |
| 1-5      | 2              | 3           |
| 1-5      | 3              | 4           |
| 1-5      | 4              | 5           |

The scale to use is a global parameter (`security_objective_scale` in the general settings, `1-4` by default). It has no impact on the encoding in the database, which always uses the internal value.

## Frameworks

The fundamental object of CISO Assistant for compliance is the framework. It corresponds to a given standard, e.g. ISO27001:2013. It mainly contains requirement nodes. A requirement node can be assessable or not (e.g. title or informational elements are not assessable). Assessable requirement nodes can be simply called "requirements".
The structure (tree) of requirements is defined by the requirement node objects. The _parent_urn_ of a requirement node can either be the URN of another requirement node or null for top-level objects. This makes it simple to define the structure of a framework. An assessable requirement node can be the child of another assessable requirement node, which is very convenient for frameworks that have lists of conditions attached to a requirement.

The implementation_groups field contains a list (JSON) of the implementation groups where the requirement node is found, when this is relevant (e.g. for CMMC or CIS). Implementation groups are identified by their ref_id string. Implementation groups are independent, a requirement can be a member of any implementation group. Implementation groups are defined in the implementation_groups_definition json field (None by default), that contains a list of objects containing the following fields (example for CMMC):

```json
{
  "ref_id": "1",
  "name": "Foundational",
  "description": "Practices that correspond to the basic safeguarding requirements specified in 48 CFR 52.204-21 commonly referred to as the FAR Clause",
  "default_selected": true
}
```

A requirement node can be covered by typical reference controls. A requirement node can cover typical threats. This information is provided in the form of optional links between requirement nodes and reference controls/threats. This is only informative, but is an important added value of CISO Assistant.

A requirement node can have a positive integer weight, that is used for score weighting. The default weight (if undefined) is 1.

A requirement node has an "importance" field that can take the following values: mandatory/recommended/nice to have/undefined. The default value is "undefined".

Combining importance=mandatory with result=non-compliant/partially compliant can be used to generate a list of attention points in an audit.

The order_id variable allows sorting the requirement nodes, it starts at 0 and is incremented automatically in a given group at import.

```yaml
{
  - urn: urn:intuitem:risk:req_node:example-questionnaire:1_governance-1
        assessable: true
        weight: 1
        importance: mandatory
        depth: 2
        ref_id: Governance-1
        name: Access and governance policy
        description: >
          The company implements an access control and governance policy tailored to its needs.
        annotation: >
          A well-defined access policy ensures the protection of sensitive systems and data.
        typical_evidence: >
          Copy of the access management policy, description of roles and responsibilities.
        implementation_groups:
          - "base"
}
```

A framework always has a numerical score scale from min_score to max_score. If not explicit, the default values are 0 and 100 (percentage). It is also possible to have a scores_definition json, that contains a list of score level objects. Each score level is an object containing the following fields (example from TISAX):

```json
{
  "score": 1,
  "name": "Performed",
  "description": "Principle:\\nA process is followed which is not or insufficiently documented (“informal process”) and there is some evidence that it achieves its objective.\\nDefinition:\\n- The implemented process achieves its (process) purpose.\\n- The intended base practices are verifiably performed."
}
```

When present, the scores_definition allows customizing the score display as a drop-down list.

Note: the score scale for a framework can be overridden when creating a compliance assessment.

## Threats

Threats are referential objects used to clarify the aim of a requirement node or an applied control. They are informative, assessments can be realised without using them.

## Vulnerabilities

Vulnerabilities are used to clarify a risk scenario and to follow remediations, e.g. after a pentest. They are informative, risk assessments can be realised without using them. Reference to CVE, CISA KEV or any other catalog is done by linking the vulnerability to security advisories and CWEs (models `SecurityAdvisory` and `CWE` of the `sec_intel` application), but this is not mandatory. Therefore, custom vulnerabilities can also be defined, e.g. to point out a weakness in an internal process.

Vulnerabilities have a status among the following values: --/potential/exploitable/mitigated/fixed/not_exploitable/unaffected.

A security advisory has a source (CVE/EUVD/GHSA/other), aliases, a publication date, CVSS and EPSS scores, a list of references and an `is_actively_exploited` flag.

The `references` JSON field specified initially on vulnerabilities (ref_id, reference_link, is_cve, is_kev) no longer exists.

Vulnerabilities also have a ref_id (defaults to empty string), a name, a description, and a severity within values --/info/low/medium/high/critical (coded as an integer from -1 to 4).

## Reference controls

Reference controls are templates for Applied controls. They facilitate the creation of an applied control, and help to have consistent Applied controls. They are not mandatory to create an applied control, but recommended.

Reference controls have a category within the following possibilities: --/Policy/Process/Technical/Physical/Procedure.

Reference controls have a csf_function within the following possibilities: --/Govern/Identify/Protect/Detect/Respond/Recover.

## Applied controls

Applied controls are fundamental objects for compliance and remediation. They can derive from a reference control, which provides better consistency, or be independent.

An applied control has the following specific fields:

- a category (same as reference controls)
- a csf_function (same as reference controls)
- a status (--/to do/in progress/on hold/active/degraded/deprecated)
- a priority (--/1 to 4)
- a start date
- an Estimated Time of Arrival date
- a validity date (expiry_date field)
- an effort (--/XS/S/M/L/XL)
- an impact (control_impact field, --/1 to 5)
- a cost (JSON: a currency, an amortization period, and build and run costs, each made of a fixed cost and a number of people-days)
- a url link
- a progress (progress_field, between 0 and 100, set to 100 when the status is active)

When an applied control derives from a reference control, the same category and csf_function are proposed, but this can be changed.

A cost without currency takes the global currency that is defined in global settings.

## Compliance and risk assessments

Both types of assessments have common fields:

- a name
- a description
- a version (defined by the analyst)
- an Estimated Time of Arrival date
- a due date
- a status: (--/planned/in progress/in review/done/deprecated) that facilitates reporting.
- a list of authors
- a list of reviewers
- an observation
- an is_locked boolean

Reviewers are notified when they are assigned to an assessment.

Reviews are handled by validation flows. A validation flow (`ValidationFlow`) is requested by a user from an approver, with request notes and an optional deadline. It can cover several objects at once: compliance assessments, risk assessments, findings assessments, entity assessments, EBIOS RM studies, quantitative risk studies, business impact analyses, evidences, security exceptions, policies and others. Its status is one of submitted/accepted/rejected/revoked/expired/dropped/change requested, and each step is recorded as a `FlowEvent`.

Not implemented: the review objects specified initially (one review per reviewer, with the states created/submitted/validated/changes requested/deprecated), the rule that the _done_ status can only be set once each reviewer has validated the assessment, the notification of reviewers when the status goes from _in progress_ to _in review_, and the deprecation of a review when the assessment is changed.

### Compliance assessments

When a compliance assessment is created, each requirement of the corresponding framework is linked to a requirement assessment object. To cover a requirement, the assessor shall link it to Applied controls.

Here are the specific fields for requirement assessments:

- result: --/compliant/partially compliant/non-compliant/not applicable
- score: --/`<integer value from min_score to max_score>`.
- a status: (todo/in progress/in review/done) that facilitates reporting.

The compliance assessment score is not stored: it is calculated when at least one requirement assessment is scored. With the default calculation method, we calculate the average of scored requirement assessments (ignoring requirement assessments with an undefined score or with result not-applicable). See `score_calculation_method` and `anchor_na_to_target` below.

Requirement assessments can have attached evidences. An evidence contains a name, a description, a status and an expiry date. Its attached file or url link is carried by its revisions (`EvidenceRevision`), which are versioned.

The auditor is free to use the result field (qualitative assessment), the score field (quantitative assessment), or both of them.

Compliance assessments have a selected_implementation_groups field that contains the selected implementation groups. The None default value consists in selecting all groups, which makes sense also for the case no implementation groups are defined.

For the sake of performance, when a change is done on the selected implementation groups, the "selected" field of corresponding requirement assessments is updated. When changing the selection, no data shall be lost, so auditors can easily test the effect of various selections.

Note: the selection is persistent, and used in particular for reporting and analytics. The UX could provide dynamic capacity to show or hide implementation groups independently of the selection (e.g. a button "show unselected requirements").

If the framework used by the compliance assessment has default_selected implementation groups, then the corresponding IGs are selected initially.

Compliance assessments have a score scale (min_score, max_score, score definition) that is inherited from the corresponding framework. Unless the framework locks its scale (see below), another score scale can be specified for the assessment, through a preset (`score_scale_preset`) or with its own range and score definition. The presets are:

- 0-100
- 0-5
- 1-5
- 1-4
- 0-3

Not implemented: the CMMI (1-5, Initial/Managed/Defined/Quantitatively Managed/Optimizing) and 0-10 scales specified initially.

A framework whose standard defines the scale sets `score_scale_locked`: its audits keep the framework scale (the framework is scale-bound, like a framework that computes scores from its questions). A framework can also set `score_calculation_method` (`average` by default, `sum` or `average_of_averages`), the method proposed for its new audits, and `anchor_na_to_target` and `target_score` (also proposed for its new audits). Each entry of `implementation_groups_definition` can set its own `target_score`: an audit gets the highest target of its selected groups, a group without one counting as the framework's.

Exports specific to a framework, such as a publisher's official self-assessment template, are registered in `core.framework_exports` by their own module (e.g. `core.cyfun`). An audit lists those it supports in `framework_exports`, served at `compliance-assessments/{id}/framework-exports/{ref_id}/`.

### Question and answer format

Questions are stored as `Question` rows attached to a requirement node, with their `QuestionChoice` rows. Answers are stored as `Answer` rows attached to a requirement assessment, pointing to the question and, for choice questions, to the selected choices. The json fields `questions` (on requirement nodes) and `answers` (on requirement assessments) specified initially no longer exist.

A question has a type among text/number/boolean/unique_choice/multiple_choice/date/file/object_reference.

In a library, the questions of a requirement node are declared in the following format, and the API exposes questions and answers in the same shape:

- questions:

```json
{
  "urn:intuitem:risk:req_node:example:a.1:question:1": {
    "type": "unique_choice",
    "text": "Do you maintain an access control policy?",
    "choices": [
      {
        "urn": "urn:intuitem:risk:framework:example:answer01:choice:1",
        "value": "yes",
        "add_score": 20,
        "compute_result": "compliant",
        "select_implementation_groups": ["1"],
        "description": "Indicates that a formal access control policy is in place", // (optional, to add context if needed without overloading the interface),
        "color": "#28a745" // to be retrieved with the excel cell
      },
      {
        "urn": "urn:intuitem:risk:framework:example:answer01:choice:2",
        "value": "no",
        "add_score": 0,
        "compute_result": "non_compliant",
        "description": "No policy exists or is documented",
        "color": "#dc3545"
      }
    ]
  },

  "urn:intuitem:risk:req_node:example:a.1:question:2": {
    "type": "unique_choice",
    "text": "Is the policy reviewed annually?",
    "depends_on": {
      "question": "urn:intuitem:risk:req_node:example:a.1:question:1",
      "answers": [
        "urn:intuitem:risk:framework:example:answer01:choice:1"
      ],
      "condition": "any"
    },
    "choices": [
      {
        "urn": "urn:intuitem:risk:framework:example:answer02:choice:1",
        "value": "yes",
        "add_score": 10,
        "compute_result": "compliant",
        "select_implementation_groups": ["2"]
      },
      {
        "urn": "urn:intuitem:risk:framework:example:answer02:choice:2",
        "value": "no",
        "add_score": 0,
        "compute_result": "non_compliant"
      }
    ]
  },

  "urn:intuitem:risk:req_node:example:a.1:question:3": {
    "type": "multiple_choice",
    "text": "Which access controls are implemented?",
    "depends_on": {
      "question": "urn:intuitem:risk:req_node:example:a.1:question:1",
      "answers": [
        "urn:intuitem:risk:framework:example:answer01:choice:1"
      ],
      "condition": "any" // or "all" (optional, defaults to "any")
    },
    "choices": [
      {
        "urn": "urn:intuitem:risk:framework:example:answer03:choice:1",
        "value": "Role-based access control",
        "add_score": 5,
        "compute_result": "compliant"
      },
      {
        "urn": "urn:intuitem:risk:framework:example:answer03:choice:2",
        "value": "MFA for privileged accounts",
        "add_score": 5,
        "compute_result": "compliant",
        "select_implementation_groups": ["1", "2"]
      },
      {
        "urn": "urn:intuitem:risk:framework:example:answer03:choice:3",
        "value": "Audit logging",
        "add_score": 5,
        "compute_result": "compliant"
      },
      {
        "urn": "urn:intuitem:risk:framework:example:answer03:choice:4",
        "value": "None of the above", // or N/A
        "add_score": 0,
        "compute_result": "non_compliant"
      }
    ]
  }
}
```

- answers:

```json
{
    "urn:intuitem:risk:req_node:example:a.1:question:1": "urn:intuitem:risk:framework:example:answer01:choice:1",
    "urn:intuitem:risk:req_node:example:a.1:question:2": "urn:intuitem:risk:framework:example:answer02:choice:2",
    "urn:intuitem:risk:req_node:example:a.1:question:3": [
        "urn:intuitem:risk:framework:example:answer03:choice:1",
        "urn:intuitem:risk:framework:example:answer03:choice:2"
    ]
    ...
}
```

### Automation based on questions

Questions can have additional fields for automation.

#### Score computing

- add_score: `<integer-value>`

The score is calculated based on this choice. The integer value can be positive or negative.

Each question has a weight (1 by default). The score of a requirement assessment is the weighted mean of the selected add_score values. When the score calculation method of the audit is `sum`, it is the weighted sum instead, projected on the range that the same questions reach without weights. An `aggregation` key (`sum` or `mean`) in the scores definition of the audit takes precedence. The result is clipped by the scale.

The score is only set once every visible question is answered. Free-text questions are ignored.

The computed score can be replaced manually: `is_score_overridden` then keeps the manual score, while the result still follows the answers.

#### Result computing

- compute_result: `<string-value>`

Each choice can declare the compliance contribution it carries. Accepted values are:

- `"compliant"` — the choice contributes to compliance
- `"non_compliant"` — the choice contributes to non-compliance
- `"partially_compliant"` — the choice contributes a partial compliance result
- `"not_applicable"` — **neutral**: the choice is dropped from the aggregation. The requirement is marked `not_applicable` only when every contributing choice resolves to `not_applicable`. To force a whole requirement to `not_applicable` based on one scoping question (e.g. _"Do you process personal data? -> No"_), use `depends_on` so the dependent questions are hidden when the scoping answer is picked.
- `null` or omitted — the choice is **neutral** and does not contribute to the result

Legacy boolean literals are still accepted for backward compatibility with older library YAMLs: `true` is treated as `"compliant"`, `false` as `"non_compliant"`.

When compute_result is defined on one or more selected choices across the answered visible questions of a requirement, the overall result is aggregated as follows:

1. Neutral entries (`null` / omitted, and `"not_applicable"`) are dropped from the pool.
2. If no contribution remains and at least one of the dropped entries was `"not_applicable"`, the result is `"not_applicable"`.
3. Otherwise, if the pool contains both `"compliant"` and `"non_compliant"` entries, or any `"partially_compliant"` entry, the result is `"partially_compliant"`.
4. Otherwise, if the pool contains only `"non_compliant"` entries, the result is `"non_compliant"`.
5. Otherwise (pool contains only `"compliant"` entries), the result is `"compliant"`.

A result is only computed once every visible question is answered (free-text questions are ignored): until then, the requirement remains `"not_assessed"`, as it does when no answered choice contributes a compute_result. When no question is visible, the requirement is `"not_applicable"`. A requirement whose choices carry no compute_result keeps the result that was set manually.

The rules above are the default aggregation (`result_aggregation` = `per_answer` on the framework). With `result_aggregation` = `tiered_all`, each question states a tier, read from the results its choices can set: `compliant`, otherwise `partially_compliant`, otherwise a blocking statement when its choices can only set `non_compliant`. A tier is earned when every question stating it is answered with the result of that tier, and the highest earned tier gives the result. A blocking statement answered `non_compliant` gives `non_compliant` outright, and so does a set of answers that earns no tier. When the questions are only blocking statements and none is answered `non_compliant`, the result is `compliant`. As in the default aggregation, `not_applicable` answers are neutral.

#### IG piloted selection

- select_implementation_groups: <IG1, IG2, ...>

This choice provokes the selection of the indicated IG to the selected_implementation_groups of the compliance assessment.

If there is at least one select_implementation_groups field in the framework, then the selection of IGs is deemed to be in piloted mode:

- The IGs that at least one choice can select are piloted: their selection is computed from the answers, and a manual selection of these IGs is overwritten.
- The user can still select the other IGs.
- The list of selected IGs is computed as the union of the default_selected IGs, the IGs that are selected via the select_implementation_groups choices of the answered visible questions, and the other IGs selected by the user. This is done at each saving of an answer, and when the compliance assessment is updated.

### Requirement Mapping set

Requirement mapping sets are referential objects that describe relations between requirements from a source framework to a target framework. The definition of requirement mapping sets is based on the NIST OLIR program (see [https://nvlpubs.nist.gov/nistpubs/ir/2022/NIST.IR.8278r1.ipd.pdf](https://nvlpubs.nist.gov/nistpubs/ir/2022/NIST.IR.8278r1.ipd.pdf)).

A requirement mapping set points to its source framework and to its target framework, and contains requirement mappings (`RequirementMapping` rows). The json attribute mapping_rules specified initially no longer exists.

A requirement mapping contains:

- a source requirement (link to a requirement node)
- a target requirement (link to a requirement node)
- a rationale giving the explanation for why a Source Document Element and a Target Document Element are related. This will be syntactic, semantic, or functional.
- a relationship that provides the type of logical relationship that the OLIR Developer asserts the Source Document Element has compared to the Target Document Element. The Developer conducting the assertion should focus on the perceived intent of each of the Elements. This will be one of the following: subset, intersect, equal, superset, or not_related.
- a strength of relationship, optionally providing the extent to which a Source Document Element and a Target Document Element are similar. It is typically between 0 (no relation) and 10 (equal).
- an annotation

Requirement mappings are used to automatically generate a draft compliance assessment for a target framework, given existing source assessments.

The inference reads what each mapping proves about its target requirement, from its relationship and from the result of its source (see [Infer mapped compliance from what each link proves](decisions/mapping-inference-proven-facts.md)):

| Relationship      | Source compliant | Source partially compliant | Source non-compliant |
| ----------------- | ---------------- | -------------------------- | -------------------- |
| equal, superset   | all met          | some met, some unmet       | all unmet            |
| subset, intersect | some met         | some met, some unmet       | some unmet           |

The following inference rules are used:

- a not assessed source proves nothing, nor does a not applicable source on a subset or intersect mapping. A not applicable source on an equal or superset mapping makes the target not applicable.
- when the facts gathered on a target requirement are consistent, they give its result: all met gives compliant, otherwise a met part gives partially compliant, otherwise an unmet part gives non-compliant.
- when they contradict each other (all met with an unmet part, or all unmet with a met part), the target takes the most restrictive of the results its mappings give alone, in the order non-compliant, partially compliant, not assessed, compliant, not applicable.
- all requirement mappings are described in the mapping_inference field.

### Risk assessments and risk matrices

A risk assessment is based on scenarios, covered by Applied controls. Gathering the risk scenarios constitutes the "risk identification" phase.

The risk matrix of a risk assessment can be changed after its creation. The probabilities and impacts of its scenarios that are outside the scale of the new matrix are then brought back into it, and the result shall be reviewed.

Not implemented: the _risk_assessment_method_ field specified initially, with the values 0 (risk matrix)/1 (Open FAIR). Quantitative analysis is done with separate objects (see [Quantitative Risk Analysis](#quantitative-risk-analysis)).

To analyse the risk, each scenario contains Existing Controls (a text and a list of applied controls), proposed controls, and a probability, an impact and the resulting risk level at three stages: inherent, current and residual (fields _inherent_proba_, _inherent_impact_, _inherent_level_, and the same with the _current__ and _residual__ prefixes).

Not implemented: the json fields _current_risk_vector_ and _residual_risk_vector_ specified initially, aimed at keeping the data used to calculate the estimation, to facilitate using an assistant to estimate probability and impact, or for advanced methods like openfair.

A risk scenario contains a treatment option with the values open/mitigate/accept/avoid/transfer/cancelled

A risk scenario also contains a "strength of knowledge", within the values --/0 (Low)/1 (Medium)/2 (High). This can be used to represent a third dimension of risk, as recommended by the Society for Risk Analysis. The field "justification" can be used to expose the knowledge.

A risk scenario also contains qualifications. It can have owners (actors), a risk origin (a terminology), antecedent scenarios and a target treatment date.

The risk evaluation is automatically done based on the selected risk matrix.

## Risk matrices

Risk matrices are referential objects that are imported from a library.

The definition JSON field (`json_definition`) has the following format. It can also contain the keys `strength_of_knowledge` and `ebios_rm`.

```json
{
  "probability": [
    { "abbreviation": "L", "name": "Low", "description": "Unfrequent event" },
    {
      "abbreviation": "M",
      "name": "Medium",
      "description": "Occasional event"
    },
    { "abbreviation": "H", "name": "High", "description": "Frequent event" }
  ],
  "impact": [
    { "abbreviation": "L", "name": "Low", "description": "<100k$" },
    {
      "abbreviation": "M",
      "name": "Medium",
      "description": "between 100 to 1000k$"
    },
    { "abbreviation": "H", "name": "High", "description": ">1000k$" }
  ],
  "risk": [
    {
      "abbreviation": "L",
      "name": "Low",
      "description": "acceptable risk",
      "hexcolor": "#00FF00"
    },
    {
      "abbreviation": "M",
      "name": "Medium",
      "description": "risk requiring mitigation within 2 years",
      "hexcolor": "#FFFF00"
    },
    {
      "abbreviation": "H",
      "name": "High",
      "description": "unacceptable risk",
      "hexcolor": "#FF0000"
    }
  ],
  "grid": [
    [1, 2, 2],
    [0, 1, 2],
    [0, 0, 1]
  ]
}
```

## Risk acceptance

A risk acceptance can be asked on a list of scenarios. It is directed to an approver that should be the risk owner. The approver must be allowed to approve risk acceptances in the domains concerned.

The state of a risk acceptance can be: created/submitted/accepted/rejected/revoked

The justification field can be edited only by the approver.

When a risk acceptance is accepted, the treatment of its scenarios is set to _accept_. When it is revoked, the treatment goes back to _open_ for the scenarios that are still on _accept_ and are not covered by another accepted risk acceptance.

Not implemented: restricting the request to scenarios that are part of validated risk assessments (assessment in the _done_ state with at least one reviewer), and freezing the corresponding risk assessments once a risk acceptance is active.

## Security exceptions

Security exceptions are used to trace assumed non-compliances, whether for assets, requirement assessments, risk scenarios, applied controls, vulnerabilities, or even something not linked to an existing object.

Security exceptions can have zero, one or several owners (actors).
Security exceptions can have zero, or one approver. This field is deprecated: the approval of a security exception is requested with a validation flow.

Security exceptions are linked to applied controls by a single relation, which does not tell a control concerned by the exception from a control that mitigates it.

Security exceptions also have the following fields:

- ref_id (defaults to empty string)
- name
- description
- severity within values --/info/low/medium/high/critical (coded as an integer from -1 to 4)
- status within values draft/in_review/approved/rejected/resolved/expired/deprecated
- expiration date (expiration_date field)

Not implemented: reserving to the approver the capability to set the status to approved. Any user allowed to change a security exception can set its status.

A validation flow covering security exceptions carries its outcome onto them: an accepted flow approves the exceptions still in draft or in review, a rejected flow rejects them, and a revoked flow sends approved exceptions back to review.

Security exceptions are located in the governance menu.

The performance of the UX shall be optimized, by avoiding preloading all possible targets for the security exception.

## Incidents

Significant security incidents can be traced in CISO Assistant. An incident object has the following fields:

- ref_id/name/description
- qualifications
- severity: Critical/Major/Moderate/Minor/Low/unknown (coded as an integer from 1 to 6, Moderate by default)
- status: new/ongoing/resolved/closed/dismissed
- detection: internally detected/externally detected
- dates (reported_at, occurred_at, resolved_at), a link, a resolution, a root cause, an is_bcp_activated flag and NIS2 notification fields

Incidents can be linked to threats, assets, vulnerabilities, entities, applied controls, task templates and owners (actors).

Incidents contain a table of timeline_entry objects.

Timeline_entry objects have the following fields:

- entry (a string to describe the entry)
- entry_type within detection/mitigation/observation/status_changed/severity_changed
- observation
- timestamp (we can report an event that has occurred in the past)

status_changed and severity_changed entries are automatically generated.

Entry type cannot be updated.

## Libraries

Libraries can contain:

- frameworks (including requirement nodes)
- threats
- reference controls
- risk matrices
- requirement mapping sets
- TTP catalogs, tactics and techniques
- metric definitions
- quick forms
- presets
- workflows
- audit guides

It is recommended that libraries be modular, with only one type of object, but this is not mandatory.

Libraries have a copyright that contains relevant copyright information.

Libraries have a URN to uniquely identify them.

Libraries have a locale that describes the main locale for the whole content of the library.

Libraries have an integer version that completes the URN. The highest version for a given URN shall always be privileged. So:

- a library loading is performed if and only if there is no greater or equal version already loaded, for the same urn.
- if a breaking change is necessary, the URN should be changed.

Libraries have a provider (which entity produced the original content), and a packager (which entity made the library). Objects in the library inherit their provider from the library's.

Libraries can depend on other libraries, thanks to the "dependencies" section, that contains a list of URNs. When loading a library, CISO Assistant first loads the dependent libraries. If a dependency is missing, the loading is cancelled.

When a library is loaded, this loading is stored in the database, and the corresponding objects keep a link to the library. This allows removing all objects from a library in a single action.

Deleting a library is possible only if none of its objects is currently used. Removing individual elements of a library is not possible. Dependencies are not concerned by the deletion, they should be deleted individually.

There is a hidden boolean flag "autoload" on stored libraries that indicates if this library should be auto-loaded at startup. The value is false by default, except for requirement mapping sets. When unloading a library, the flag is set to false.

Loaded requirement mapping sets are cached in memory. As an exception, their dependencies are not loaded automatically.

## Referential objects

Frameworks (including requirement nodes), mappings, threats, reference controls and risk matrices are called "referential objects", as they constitute the basis of an assessment.

Referential objects can be downloaded from a library. They are called "global referential objects" or "library objects" in that case, and they have the following characteristics:

- they have a non-null URN identifier _urn_ of the form: `urn:intuitem:<domain>:<object_type>:[<framework>:]<short_id>`. Client-defined URNs are also possible. The framework part is present for items that are part of a framework.
- they are read-only in the database once imported. They can be removed only by removing the corresponding library.
- they are attached to the root folder.
- They can be read by the members of the root folder, through its default role (see [Default role](#default-role)).
- The URN is unique.
- They have a link to their library.

Conversely, a referential object with a null URN is called a "local referential object" and has the following characteristics:

- it is created by a user in a given domain (not in the root folder)
- it can be edited with proper permission.
- The URN cannot be edited and is hidden.

Referential objects have the following optional fields:

- ref_id: reference used in the standard for this object (e.g. A.5.5).
- annotation: provided by the library packager or the user to clarify the meaning of the object. They can be used for search, and are displayed when available.
- provider: describes where the object comes from, e.g. ISO, NIST, CIS, MITRE ATT&CK...
- translations: JSON containing the translations of the object.

Framework and risk matrix objects can only come from a library.

The URN allows in particular having a threat or reference control used in several frameworks.

It is possible to mix global and local referential objects. For example, a client can use threats coming from the MITRE referential and also define custom threats directly in CISO Assistant.

Note: links to URN occur only in libraries, links in the database shall always use the UUID of the object.

Not implemented: a library_manager role to manage library objects.

## Referential objects translation

Referential objects translations are contained inside a JSON called previously _translations_. The translation takes place directly inside the yaml at the point where the object is defined.

Example:

```yaml
{
    - urn: urn:intuitem:risk:req_node:iso27001-2022:4
      assessable: false
      depth: 2
      parent_urn: urn:intuitem:risk:req_node:iso27001-2022:core
      ref_id: '4'
      name: 'Context of the organization '
      translations:
        fr:
          name: Contexte de l'organisation
          description: null
        ...
}
```

Everything in the library can be translated, from the library itself to the last object. To specify that the library is available in a language other than the default one, the _translations_ field has to be filled for the language(s) concerned.

Example:

```yaml
{
    urn: urn:intuitem:risk:library:iso27001-2022
    locale: en
    ref_id: ISO/IEC 27001:2022
    name: International standard ISO/IEC 27001:2022
    description: "Information security, cybersecurity and privacy protection \u2014 Information\
    \ security management systems \u2014 Requirements"
    copyright: See https://www.iso.org/standard/27001
    version: 3
    provider: ISO/IEC
    packager: intuitem
    translations:
    fr:
        name: Norme internationale ISO/IEC 27001:2022
        description: "S\xE9curit\xE9 de l'information, cybers\xE9curit\xE9 et protection\
        \ de la vie priv\xE9e \u2014 Information syst\xE8me de management de la s\xE9\
        curit\xE9 \u2014 Exigences"
        copyright: Voir https://www.iso.org/standard/27001
}
```

## Internationalization approach

The general approach is to translate everything in the frontend. We use paraglide to facilitate this process.

One notable exception is that referential objects are translated by the backend. The Accept-Language header in the request is used to indicate which language is used on the frontend side. The backend selects the most appropriate language to use (either the requested language, or the default language of the library).

Some user-defined, non-referential objects are localized in the same way, with a "translations" field: terminologies and asset classes.

Not implemented: a dedicated mixin "CustomTranslations" extending this to the other user-defined objects, with a non-intrusive UX that proposes localization only as an option.

Note: generated documents (pdf, excel, word) are currently translated in the backend, but this should be migrated to the frontend.

## Access control model

All objects in CISO Assistant follow a simple and consistent RBAC IAM model, including IAM objects themselves.

### Granularity

There are two dimensions: rights and perimeter.

The granularity of rights is mapped on the Django convention:

- Add
- View
- Change
- Delete

There is one such right for each type of object. This is the standard Django model for views.

Practically, the Add, Change or Delete permissions require the View permission. This is an assumption for the UI.

The perimeter for access control is based on the folder concept, with all its content, including subfolders. Boolean parameters allow a finer-grained definition of the perimeter, as will be seen later.

Practically, the perimeter is either:

- global, corresponding to the root folder
- a domain, corresponding to a folder of level 1.

### Folder organization

For access control purposes, CISO Assistant data is organized in a tree of folders, starting from a root folder. The organization of the tree is not hardcoded, it is entirely determined by configuration. Any object in CISO Assistant is attached to a folder (including folders), either directly or indirectly through a parent object that is attached to a folder. The root folder is attached to None.

A folder contains the following attributes:

- name: the short name given to the folder
- description: a longer description of the folder
- content_type: an enum representing the type of content: GLOBAL, DOMAIN, ENCLAVE or PERSONAL.
- parent_folder: the parent folder. None for root folder.
- default_role: the role that the folder grants to its members (see [Default role](#default-role)). Can be None.

Currently, the folder organization is as follows:

- The root folder has content_type=GLOBAL.
- The root folder contains the library objects, IAM objects such as users and roles, and global objects such as the main entity.
- Domains (content_type=DOMAIN) are subfolders of the root folder. Enclaves are subfolders of a domain.
- Folders are displayed as domains: the list of domains shows the root folder and the domains. Enclaves and personal folders are not listed.

### Roles and role assignments

To simplify access control, we use an RBAC model.

| Role                   | Codename  | Permissions                                                                                                                       |
| ---------------------- | --------- | --------------------------------------------------------------------------------------------------------------------------------- |
| Administrator          | BI-RL-ADM | full access (except approval), and specifically management of domains, users and user rights                                      |
| Domain manager         | BI-RL-DMA | full access to selected domains (except approval), in particular managing rights for these domains. Read access to global objects |
| Analyst                | BI-RL-ANA | read-write access to selected domains. Read access to global and domain objects                                                   |
| Reader                 | BI-RL-AUD | read access to selected domains                                                                                                   |
| Approver               | BI-RL-APP | like reader, but with additional capability to approve risk acceptances                                                           |
| Baseline reader        | BI-RL-BSL | read access to shared objects (frameworks, risk matrices, reference controls, threats...). Default role of the root folder        |
| Third-party respondent | BI-RL-TPR | answers the questionnaire addressed to a third party and manages its evidences, inside an enclave                                 |
| Respondent             | BI-RL-ADE | answers the requirements of an audit and manages the related evidences and applied controls                                       |
| Technical tester       | BI-RL-TST | manages posture assessments, findings assessments and findings                                                                    |

Not implemented: the referential_manager role (capacity to manage referentials in the root folder) and the Reviewer role (like reader, but with additional capability to review assessments) specified initially.

Note: a Django superuser is given administrator rights automatically on startup.

Principals are either:

- users
- groups of users

Role assignments are described as a table containing the following attributes:

- user: the user that receives the role assignment (can be None)
- user_group: the group that receives the role assignment (can be None)
- role: the role assigned to the principal
- perimeter_folders: list of folders that form the perimeter of the assignment.
- is_recursive: a boolean indicating if the perimeter includes the subfolders

This table is the golden source of all access management in CISO Assistant, no additional information is necessary to know who has access to what.

### Group membership

User groups are attached to a folder (a domain). Their membership — the reverse side of the `User` ↔ `UserGroup` relation — is therefore managed on the **group**, gated by `change_usergroup` on the group's folder, rather than on the globally-scoped `User` object (which would require `change_user`, an administrator-only right). This lets a domain manager add and remove the members of the groups in their domain without being able to edit user accounts: only the membership link is affected, never a user attribute, and the roles a member gains are bounded by the group's own (domain-scoped) role assignments. See [User Group Membership Management](../user-group-membership.md).

### Default role

The boolean attribute is_published, that made an object visible in read-only mode from the subfolders, no longer exists (see [Remove all `is_published` fields](decisions/is-published-field-removal.md)).

Shared objects are now made visible by the default role of a folder (`default_role`): the folder grants that role, non-recursively, on itself only, to its members. The members of a folder are the people that its own IAM groups, and the IAM groups of its subfolders, grant roles to. The root folder carries the baseline reader role as default role. For example, if a reference control F1 is in the root folder, a user who holds a role through an IAM group of a domain can see and use F1 (but not modify it, even if given update access in the domain).

Third parties and service accounts are not members of any folder: they only get what their own role assignments name.

### Built-in objects

Built-in objects are predefined in CISO Assistant. They can be viewed following the general IAM model, but they cannot be deleted or changed. A built-in object is characterized by the "builtin=True" attribute.
Types that can be built-in are in particular: folders, roles, role assignments and groups, but also libraries, terminologies, asset classes and the main entity.

Names of built-in objects can be internationalized.

## SSO

Global SSO settings for the instance are defined in a dedicated object SSO_SETTINGS.

A user can be authenticated either locally or with SSO.

When SSO is activated, all users can use SSO.

When the force_sso global flag is set, all users without keep_local_login:

- have their password disabled,
- cannot ask for a password reset,
- cannot have their password changed by an administrator.

## TPRM evolution

### Objective

The goal of Third-Party Risk Management is to manage the risk incurred by a provider (vendor, partner, supplier, contractor, service provider). The point of view for the modeling is focusing on risk.

### Retained approach

The following approach has been retained:

- An "entity" model is added to model third parties in a generic way.
- A third party is an entity that is a provider of the entity representing the client using CISO Assistant.
- An evaluation of a third party is based on a compliance assessment, to leverage a huge amount of existing models and code.
- This compliance assessment is done by the third party.
- This compliance assessment is reviewed by the client, requirement by requirement.
- An import/export functionality for compliance assessments shall be available to transmit a filled questionnaire from the third party to the client.
- Review features are added to compliance assessment to enable this workflow in a generic way.
- A requirement node can include questions (which is a generic improvement, as many frameworks have questions), as a JSON form. This will correspond to a JSON answer in the corresponding requirement assessment.

### Entity-relationship diagram

```mermaid
erDiagram

    ASSET                 }o--o{ SOLUTION              : leverages
    ENTITY                }o--o{ DOMAIN                : owns
    ENTITY                |o--o{ ENTITY                : is_parent_of
    SOLUTION              }o--o| ENTITY                : is_provided_to
    SOLUTION              }o--|| ENTITY                : is_provided_by
    CONTRACT              }o--o{ SOLUTION              : formalizes
    CONTRACT              }o--o{ EVIDENCE              : has
    CONTRACT              }o--o| ENTITY                : has_provider
    CONTRACT              }o--o| ENTITY                : has_beneficiary
    ENTITY_ASSESSMENT     }o--|| ENTITY                : evaluates
    ENTITY_ASSESSMENT     }o--o{ SOLUTION              : covers
    ENTITY                ||--o{ REPRESENTATIVE        : mandates
    REPRESENTATIVE        }o--o| USER                  : is
    ENTITY_ASSESSMENT     }o--o{ USER                  : is_answered_by
    ENTITY_ASSESSMENT     }o--o| COMPLIANCE_ASSESSMENT : leverages
    ENTITY_ASSESSMENT     }o--o| EVIDENCE              : leverages
    COMPLIANCE_ASSESSMENT }o--|| FRAMEWORK             : uses
    PERIMETER             |o--o{ ENTITY_ASSESSMENT     : contains

    ENTITY {
        string  ref_id
        string  name
        string  description
        string  mission
        url     reference_link
        json    legal_identifiers
        string  country
        boolean is_active
    }

    SOLUTION {
        string      name
        string      description
        string      ref_id
        int         criticality
        boolean     is_active
    }


    CONTRACT {
        string ref_id
        string name
        string description
        string status
        date   start_date
        date   end_date
    }

    ENTITY_ASSESSMENT {
        string      ref_id
        string      name
        string      description
        string      version
        date        eta
        date        due_date
        string      status
        actor[]     authors
        actor[]     reviewers
        string      observation

        string      conclusion
        int         criticality
        int         penetration
        int         dependency
        int         maturity
        int         trust
    }

    REPRESENTATIVE {
        string      email
        string      first_name
        string      last_name
        string      phone
        string      role
        string      description
    }

```

```mermaid
erDiagram
    DOMAIN          ||--o{ ENTITY_ASSESSMENT     : contains
    DOMAIN          ||--o{ CONTRACT              : contains
    DOMAIN          ||--o{ ENTITY                : contains
    DOMAIN          ||--o{ ENCLAVE               : contains
    ENCLAVE         ||--o{ COMPLIANCE_ASSESSMENT : contains
    ENCLAVE         ||--o{ EVIDENCE              : contains
```

Solutions and representatives have no folder of their own: they are scoped by the folder of their entity (the provider entity for a solution).

Not implemented: the link from an applied control to a contract, and the link from a project to an entity assessment, both specified initially.

### New models

#### Entity

An entity represents a legal entity, a corporate body, an administrative body, an association. An entity can be:

- the main subject for the current CISO Assistant instance ("main entity").
- a subsidiary of another entity.
- a provider of another entity.
- a threat actor.
- ...

An entity can own a domain. The entity that owns the global domain is the main subject for the current CISO Assistant instance.

An entity can provide a solution to another entity (see solution model). TPRM is done mainly for providers of the main entity, but nothing prevents doing an entity evaluation for any entity.

#### Entity assessment

An entity assessment is similar to a risk assessment, but focused on the risk incurred by the provider of a solution.

An entity assessment is based on a questionnaire/compliance assessment, and/or on an existing document, stored in an evidence (variable "evidence"). This allows beginning the assessment without a questionnaire, adding an existing external questionnaire if available, and starting a new integrated questionnaire later.

Typically, the main entity can use the requirement group selector to tailor the questionnaire before sending it to the third party, then a self-assessment is done by the provider, then a review is done by the main entity.

An entity assessment has the following specific fields:

- conclusion: --|blocker|warning|ok|N/A
- penetration: as defined by EBIOS RM
- dependency: as defined by EBIOS RM
- maturity: as defined by EBIOS RM
- trust: as defined by EBIOS RM

#### Solution

A solution represents what an entity provides to another.

The criticality of a solution is an integer representing the importance of the solution for the client of the solution in decreasing sensitivity (0: most critical). This can be determined roughly at the beginning, and revised after an entity or risk assessment. This number is used to prioritize entity assessments.

#### Representative

This represents a person that is linked to an entity (typically an employee), and that is relevant for the main entity, like a contact person for an assessment.

A representative can be linked to a user account (optional variable "user"). An entity assessment lists the users who answer it (variable "representatives").

### Enclave security approach

The objects manipulated by the third party (compliance assessment and evidences) are put in a dedicated folder called an "enclave". This folder is a subfolder of the domain. Enclaves are not shown in the UI, they are only used for security implementation.

### Simplifications for the MVP version

- The main entity is automatically created and owns the global domain. The name is set to "Main", and can be changed.
- Other entities own no domain.
- Solutions are automatically provided to the main entity.

## EBIOS-RM evolution

### Mapping of essential concepts

| EBIOS-RM (English)    | EBIOS-RM (French)         | CISO Assistant                                            |
| --------------------- | ------------------------- | --------------------------------------------------------- |
| Study                 | Etude                     | Study                                                     |
| Studied object        | Objet de l'étude         | Description of the Study                                  |
| Mission               | Mission                   | Mission of the reference entity added to the Study        |
| Business asset        | Valeurs métier           | Primary asset                                             |
| Supporting asset      | Bien support              | Supporting asset                                          |
| Feared event          | Evénement redouté       | Risk analysis at asset level                              |
| Impact                | Impact                    | Impact in a risk analysis                                 |
| Security baseline     | Socle de sécurité       | Compliance frameworks and audits                          |
| Risk origins          | Sources de risque         | RoTo                                                      |
| Target objectives     | Objectifs visés          | RoTo                                                      |
| Ecosystem             | Ecosystème               | Third Party Risk Management                               |
| Strategic scenarios   | Scénarios stratégiques  | Risk analysis at strategic level (focus on impact)        |
| Security controls     | Mesures de sécurité     | Reference/applied controls                                |
| Operational scenarios | Scénarios opérationnels | Risk analysis at operational level (focus on probability) |
| Risk treatment        | Traitement du risque      | Applied controls in a risk analysis                       |

### EBIOS-RM study

The type EBIOS-RM study is a sort of assessment. It contains the following specific fields:

- reference risk matrix (chosen at creation and immutable after creation)
- ref_id
- name of the study
- description of the study
- reference entity
- a list of primary assets and corresponding secondary assets (workshop 1)
- a list of audits for the security baseline (workshop 1)
- a list of feared events (workshop 1)
- a list of risk_origin_target_objective (workshop 2)
- a list of stakeholders (workshop 3)
- a list of strategic scenarios/attack paths (workshop 3)
- a list of operating scenarios (workshop 4)
- a resulting risk assessment (workshop 5)

The object feared events (workshop 1) contains the following fields:

- primary assets
- ref_id
- name
- description
- list of impact qualifications
- gravity (from the risk matrix impact scale)
- is_selected
- justification

The object risk_origin_target_objective (workshop 2) contains the following fields:

- risk origin: a terminology (`ro_to.risk_origin`), preloaded with state/organized crime/terrorist/activist/competitor/amateur/avenger/pathological/other
- target objective (text)
- target objective category: a terminology (`ro_to.target_objective_category`), optional
- motivation (--/1 very low/2 low/3 significant/4 strong) (--/très peu/peu/assez/fortement motivé)
- resources (--/1 limited/2 significant/3 important/4 unlimited) (--/limitées/significatives/importantes/illimitées)
- pertinence (--/1 Irrelevant/2 partially relevant/3 fairly relevant/4 highly relevant) (--/peu pertinent/moyennement pertinent/plutôt pertinent/très pertinent) -> calculated
- activity (--/1/2/3/4)
- is_selected
- justification

The object ecosystem entity (workshop 3) links to a TPRM entity, and contains the following fields:

- category: a terminology (`entity.relationship`)
- third-party entity from TPRM
- Dependency
- Penetration
- Cyber maturity
- trust
- is_selected
- justification

The object strategic attack path (workshop 3) contains the following fields:

- strategic scenario, which gives the risk_origin_target_objective
- ref_id
- name
- description
- affected stakeholders
- is_selected
- justification

The initial threat level, the controls and the residual threat level are carried by the stakeholders (current and residual ratings, applied controls).

The object operational scenario (workshop 4) contains the following fields:

- strategic attack path
- list of techniques/threats (typically from MITRE ATT&CK)
- description
- likelihood
- is_selected
- justification

An operational scenario can be detailed in operating modes (`OperatingMode`). An operating mode is made of kill chain steps (`KillChain`), each using an elementary action (`ElementaryAction`) that refers to a threat or to a technique. The `quotation_method` of the study (manual/express/standard/advanced) gives the way likelihood is obtained: a direct estimate, the most likely operating mode, or a rating of each elementary action.

The frontend for risk study shall propose the following steps:

- workshop 1: framing and security baseline (cadrage et socle de sécurité)
  - define the study, the reference entity and its mission
  - select/define primary assets ("valeurs métier")
    - the nature "process" or "information" can be defined as a label
  - select/define secondary assets ("biens support")
  - define feared events
  - list of reference audits
- workshop 2: risk origin/target objectives (sources de risque)
  - define risk_origin_target_objective objects
- workshop 3:
  - list of stakeholders
  - list of strategic scenarios/attack paths
- workshop 4: operational scenarios
  - list of operational scenarios
  - The risk assessment is generated automatically, thanks to a dedicated button. When the risk assessment is generated again, automatic versioning is applied, and mitigations can be copied on demand (based on ref_id of operational scenarios).
- workshop 5: risk treatment
  - After generation, a risk assessment is fully editable, to allow customisation, and the risk assessment can be managed normally as any other risk assessment.
  - risk treatment is based on the risk assessment.

```mermaid
erDiagram
    DOMAIN                ||--o{ EBIOS_RM_STUDY       : contains
    DOMAIN                ||--o{ STAKEHOLDER          : contains
    DOMAIN                ||--o{ OPERATIONAL_SCENARIO : contains
    DOMAIN                ||--o{ FEARED_EVENT         : contains
    DOMAIN                ||--o{ RO_TO                : contains
    DOMAIN                ||--o{ ATTACK_PATH          : contains

```

```mermaid
erDiagram

    FEARED_EVENT          }o--o{ ASSET                : affects
    STAKEHOLDER           }o--|| ENTITY               : qualifies
    EBIOS_RM_STUDY        ||--o{ RO_TO                : contains
    EBIOS_RM_STUDY        ||--o{ STAKEHOLDER          : contains
    EBIOS_RM_STUDY        ||--o{ OPERATIONAL_SCENARIO : contains
    EBIOS_RM_STUDY        ||--o{ FEARED_EVENT         : contains
    EBIOS_RM_STUDY        ||--o{ STRATEGIC_SCENARIO   : contains
    EBIOS_RM_STUDY        ||--o{ ATTACK_PATH          : contains
    EBIOS_RM_STUDY        }o--o{ ASSET                : contains
    EBIOS_RM_STUDY        }o--|| ENTITY               : studies
    EBIOS_RM_STUDY        }o--o{ COMPLIANCE_ASSESSMENT: leverages
    EBIOS_RM_STUDY        }o--|| RISK_MATRIX          : leverages
    EBIOS_RM_STUDY        |o--o{ RISK_ASSESSMENT      : generates
    STRATEGIC_SCENARIO    }o--|| RO_TO                : derives_from
    STRATEGIC_SCENARIO    }o--o| FEARED_EVENT         : focuses_on
    ATTACK_PATH           }o--|| STRATEGIC_SCENARIO   : derives
    RO_TO                 }o--o{ FEARED_EVENT         : corresponds_to
    OPERATIONAL_SCENARIO  |o--|| ATTACK_PATH          : derives
    OPERATIONAL_SCENARIO  }o--o{ THREAT               : leverages
    OPERATIONAL_SCENARIO  }o--o{ TECHNIQUE            : leverages
    OPERATIONAL_SCENARIO  ||--o{ OPERATING_MODE       : is_detailed_by
    OPERATING_MODE        ||--o{ KILL_CHAIN           : contains
    KILL_CHAIN            }o--|| ELEMENTARY_ACTION    : uses
    ATTACK_PATH           }o--o{ STAKEHOLDER          : leverages
    STAKEHOLDER           }o--o{ APPLIED_CONTROL      : reinforces
    FEARED_EVENT          }o--o{ QUALIFICATION        : bears

    EBIOS_RM_STUDY {
        string      ref_id
        string      name
        string      description

        string      version
        date        eta
        date        due_date
        string      status
        actor[]     authors
        actor[]     reviewers
        string      observation
        string      quotation_method
    }

    FEARED_EVENT {
        string ref_id
        string name
        string description
        int    gravity
        bool   is_selected
        string justification
    }

    RO_TO {
        terminology risk_origin
        string      target_objective
        terminology target_objective_category
        int         motivation
        int         resources
        int         activity
        int         pertinence
        bool        is_selected
        string      justification
    }

    STAKEHOLDER {
        terminology category
        int         current_dependency
        int         current_penetration
        int         current_maturity
        int         current_trust
        int         residual_dependency
        int         residual_penetration
        int         residual_maturity
        int         residual_trust
        bool        is_selected
        string      justification
    }

    STRATEGIC_SCENARIO {
        string ref_id
        string name
        string description
    }

    ATTACK_PATH {
        string ref_id
        string name
        string description
        bool   is_selected
        string justification
    }

    OPERATIONAL_SCENARIO {
        string operating_modes_description
        int    likelihood
        bool   is_selected
        string justification
    }

```

### Implementation

- EBIOS-RM objects are defined within a dedicated Django "application" ebios_rm.
- the current and residual "criticality" are calculated on stakeholders, so they are not seen as fields.
- Not implemented: the links from a perimeter or from a project to an EBIOS-RM study specified initially. A study can be gathered with other objects in a generic collection (see [Projects](#projects)).

## Domain import/export

### MVP

- It is possible to export a domain, and reimport it on another instance.
- The imported domain is created as a new child domain of the global domain.
- The name of the domain is not exported. The name of the imported domain is selected at import. It shall be unique.
- Subdomains are not exported, only the domain itself.
- Objects coming from a library shall be available on the target. If not, an error message is displayed to point to the missing library. The import can also be asked to load the missing libraries.
- Objects not coming from a library are created in the target domain, even if they come from an upper domain.
- The export is a zip file containing a json dump of concerned objects and attached evidences.
- The import is atomic, any error provokes a rollback.
- The export function is only offered by the user interface of the PRO version. The import is offered in both versions.
- The version of CISO Assistant and its schema version are published in the export. The import is refused when the export comes from a newer version.

### Additional features

- It shall be possible to see the list of objects that would be exported, and to select/deselect some of them while keeping consistency. This should include evidences with their size.
- It shall be possible to visualize objects that would be imported, and to select/deselect some of them while keeping consistency. This should include evidences with their size.
- It shall be possible to optionally export subdomains along with the domain. The import shall be flattened if the target is not a PRO version.

## Findings assessments

This new type of assessment is intended to gather and manage findings. The section is present in governance with the name "follow-up"/"Suivi".

A findings assessment has the following specific fields:

- category: --/pentest/threat hunting/red teaming/audit/self-identified/posture/responsible disclosure

A finding ("constat") has the following fields:

- ref_id/name/description
- severity, like for vulnerabilities
- a status among: --/Identified/Confirmed/Dismissed/Assigned/In Progress/Mitigated/Resolved/Closed/Deprecated

A finding can have related reference controls, applied controls, vulnerabilities, threats and evidences. It can point to an asset, and to the requirement assessment it was raised from.

## Tasks

```mermaid
erDiagram

ROOT_FOLDER_OR_DOMAIN ||--o{ TASK_TEMPLATE          : contains
ROOT_FOLDER_OR_DOMAIN ||--o{ TASK_NODE              : contains
TASK_TEMPLATE         |o--o{ TASK_NODE              : generates
ACTOR                 }o--o{ TASK_TEMPLATE          : is_assigned
TASK_TEMPLATE         }o--o{ ASSET                  : relates_to
TASK_TEMPLATE         }o--o{ APPLIED_CONTROL        : relates_to
TASK_TEMPLATE         }o--o{ COMPLIANCE_ASSESSMENT  : relates_to
TASK_TEMPLATE         }o--o{ REQUIREMENT_ASSESSMENT : relates_to
TASK_TEMPLATE         }o--o{ RISK_ASSESSMENT        : relates_to
TASK_TEMPLATE         }o--o{ FINDINGS_ASSESSMENT    : relates_to
TASK_TEMPLATE         }o--o{ FINDING                : relates_to
TASK_TEMPLATE         }o--o{ VULNERABILITY          : relates_to
TASK_TEMPLATE         }o--o{ EVIDENCE               : contains
TASK_NODE             }o--o{ EVIDENCE               : contains

TASK_TEMPLATE {
    string ref_id
    string name
    string description

    date   task_date
    bool   is_recurrent
    json   schedule
    bool   enabled
    url    link
}

TASK_NODE {
    date   due_date
    date   scheduled_date
    enum   status "pending, in progress, completed, cancelled"
    string observation
}
```

The schedule contains the following fields:

```json
SCHEDULE_JSONSCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "Schedule Definition",
    "type": "object",
    "properties": {
        "interval": {
            "type": "integer",
            "minimum": 1,
            "description": "Number of periods to wait before repeating (e.g., every 2 days, 3 weeks).",
        },
        "frequency": {
            "type": "string",
            "enum": ["DAILY", "WEEKLY", "MONTHLY", "YEARLY"],
        },
        "days_of_week": {
            "type": "array",
            "items": {"type": "integer", "minimum": 1, "maximum": 7},
            "description": "Optional. Days of the week (Monday=1, Sunday=7)",
        },
        "weeks_of_month": {
            "type": "array",
            "items": {
                "type": "integer",
                "minimum": -1,
                "maximum": 4,
            },
            "description": "Optional. for a given weekday, which one in the month (1 for first, -1 for last)",
        },
        "months_of_year": {
            "type": "array",
            "items": {"type": "integer", "minimum": 1, "maximum": 12},
            "description": "Optional. Months of the year (1=January, 12=December)",
        },
        "end_date": {
            "type": ["string", "null"],
            "format": "date",
            "description": "Optional. Date when recurrence ends.",
        },
        "occurrences": {
            "type": ["integer", "null"],
            "minimum": 1,
            "description": "Optional. Number of occurrences before recurrence stops.",
        },
        "overdue_behavior": {
            "type": "string",
            "enum": ["DELAY_NEXT", "NO_IMPACT"],
            "default": "NO_IMPACT",
            "description": "Optional. Behavior when tasks become overdue.",
        },
        "exceptions": {
            "type": ["object", "null"],
            "description": "Optional. JSON object for future exceptions handling.",
        },
    },
    "required": ["interval", "frequency"],
    "additionalProperties": False,
}
```

The schedule has no start_date: the task_date is the date the recurrence starts from for a recurring task.

The task_date is copied in the due_date of the task_node for a non-recurring task.

When enabled is set to False, the schedule is suspended (for a recurring task): nothing more is generated, and the future task nodes that are still pending and untouched are removed.

Not implemented:

- subtasks
- exceptions (the schedule only reserves the key)
- overdue_behavior (the schedule accepts the key, the behavior is NO_IMPACT)

### Implementation

Task nodes are generated at creation/update of a task_template, and when a range of the calendar is displayed: every occurrence of the displayed range gets a task node.

At creation/update of a task_template, the occurrences are generated up to an end date computed as follows, never later than the end_date of the schedule:

- 3 occurrences ahead of today
- extended to one year when this is shorter, within the limit of 53 occurrences
- capped at 2 years

A task node keeps the date of its occurrence (scheduled_date). When the schedule changes, the future task nodes that are still pending and untouched (no observation, no evidence, due_date equal to scheduled_date) are generated again, and the others are kept.

Not implemented: the daily refresh of future task_nodes with huey, and the limits specified initially (5 years for yearly frequency, 24 months for monthly frequency, 53 weeks for weekly frequency, 63 days for daily frequency).

## Campaigns

```mermaid
erDiagram

ROOT_FOLDER_OR_DOMAIN ||--o{ CAMPAIGN             : contains
CAMPAIGN              }o--o{ FRAMEWORK            : contains
CAMPAIGN              }o--o{ PERIMETER            : contains
CAMPAIGN              }o--o{ ENTITY               : contains
CAMPAIGN              |o--o{ COMPLIANCE_ASSESSMENT: contains

CAMPAIGN {
    string      name
    string      description

    string      kind
    date        start_date
    date        eta
    date        due_date
    string      status
    json        selected_implementation_groups
}

```

The domain of a campaign can be changed, like its other parameters. Changing the frameworks, the perimeters or the entities after the creation generates or removes no assessment (see below).

A campaign has a kind: internal or third-party. Its status is one of draft/in progress/in review/done/deprecated.

A campaign covers 0 to several perimeters. They are not required to be in the subtree of the campaign's domain: only a perimeter located in an enclave is refused.

When an internal campaign is created, a compliance assessment is generated for each (framework, perimeter) couple, in the folder of the perimeter.

The person in charge of each assessment is determined by metadata on the perimeter (default_assignee): these actors become the authors of the compliance assessment and are assigned to it.

When a third-party campaign is created, an entity assessment is generated for each (framework, entity) couple, in the folder of the campaign, along with its compliance assessment in an enclave.

A generated compliance assessment is linked to its campaign (variable "campaign"). An entity assessment is linked to the campaign through its compliance assessment.

The selected implementation groups of a campaign are given for each framework, and applied to the generated compliance assessments.

Starting a campaign moves its draft assignments and its planned assessments to _in progress_.

Not implemented:

- the fields ref_id, authors, reviewers and observation on campaigns.
- separate lists of frameworks for the internal scope and for the TPRM scope. The kind of the campaign replaces them.
- a risk matrix on the campaign, generating a risk analysis for each perimeter.
- generating or removing assessments when perimeters or frameworks are added or removed after the creation of the campaign, with the corresponding assessments either deleted or detached, as decided by the user.

## Quantitative Risk Analysis

```mermaid
erDiagram

ROOT_FOLDER_OR_DOMAIN ||--o{ QUANT_STUDY           : contains
QUANT_STUDY           ||--o{ QUANT_SCENARIO        : contains
QUANT_SCENARIO        ||--o{ QUANT_HYPOTHESIS      : contains
QUANT_SCENARIO        }o--o{ ASSET                 : concerns
QUANT_SCENARIO        }o--o{ THREAT                : concerns
QUANT_SCENARIO        }o--o{ VULNERABILITY         : concerns
QUANT_SCENARIO        }o--o{ QUALIFICATION         : concerns
ACTOR                 }o--o{ QUANT_SCENARIO        : owns
QUANT_HYPOTHESIS      }o--o{ APPLIED_CONTROL       : removes
QUANT_HYPOTHESIS      }o--o{ APPLIED_CONTROL       : adds
QUANT_HYPOTHESIS      }o--o{ APPLIED_CONTROL       : already_contains
QUANT_HYPOTHESIS      }o--o{ FILTERING_LABEL       : contains

QUANT_STUDY {
    string      ref_id
    string      name
    string      description

    date        eta
    date        due_date
    string      status
    actor[]     authors
    actor[]     reviewers
    string      observation
    json        risk_tolerance
    float       loss_threshold
    string      distribution_model
    json        portfolio_simulation
}

QUANT_SCENARIO {
    string      ref_id
    string      name
    string      description
    string      status
    int         priority
    bool        is_selected
    string      observation
}

QUANT_HYPOTHESIS {
    string      ref_id
    string      name
    string      description
    string      risk_stage
    json        parameters
    string      observation
    json        simulation_data
    bool        is_simulation_fresh
    bool        is_selected
}

```

A hypothesis belongs to a scenario, and has a risk stage among inherent/current/residual.

### Approach for basic Cybersecurity Risk Quantification

1. Define a study to establish the context, selecting the relevant assets.
2. Identify risk scenarios relevant for the context, e.g. by decomposing by asset and by qualification (CIA).
3. For each risk scenario, explore one or several hypotheses corresponding to various applied control setups (removing, highlighting, adding applied controls).
4. For each hypothesis, provide an estimation of probability and a 90% confidence interval for impact.
5. For each hypothesis, press the "Simulate" button to generate a Loss Exceedance Curve (Monte Carlo).
6. Define relevant aggregations of compatible hypotheses, and simulate them (Monte Carlo) to get the corresponding LEC (not implemented, see below).
7. All the LECs generated for the study are available in a reporting section.

The json field `parameters` contains:

- probability: the probability over the reference period, as a real number
- impact, expressed as:
  - distribution: the reference distribution (LOGNORMAL-CI90 for the moment)
  - lb: the LB value for the 90% CI
  - ub: the UB value for the 90% CI

Not implemented: a reference period chosen as a drop-down value (hour/day/week/month/year), and a probability calculated from a frequency (X per Y) or from a proportion (X in Y).

The json field `simulation_data` contains the MC simulation parameters (or a sampling, tbd), and the LEC points.

Not implemented: aggregations (QUANT_AGGREGATION). As specified, an aggregation can only be simulated if it contains compatible hypotheses. Two hypotheses are compatible if and only if they don't contain any control that is added in one and removed from the other.

The study stores a portfolio simulation (`portfolio_simulation`) that combines its scenarios, for each risk stage.

Notes for MVP:

- the probability is entered as a percentage
- the reference period is hardcoded to year
- aggregations are not implemented

## Asset / Actors evolution

Actors and teams are implemented. The asset part of this evolution is not.

### Actors and teams

```mermaid
erDiagram

ACTOR          |o--o| USER       : is
ACTOR          |o--o| ENTITY     : is
ACTOR          |o--o| TEAM       : is
TEAM           }o--o{ USER_GROUP : is_linked_to

TEAM {
    string      name
    string      description
    string      team_email
    user        leader
    user[]      deputies
    user[]      members
 }

```

- Actors are used for ownership of objects, instead of using users directly.
- An actor stands for exactly one user, one team or one entity. Its type (user, team or entity) is derived from this link, it is not stored. There is no actor for a user group.
- Teams are created and updated by domain managers.

### Asset relations (not implemented)

The following specification is not implemented. An asset keeps its parent relation (`parent_assets`) and its `overridden_children_capabilities`. It has the json fields `security_capabilities` and `recovery_capabilities`, but no `inherit_objectives` or `inherit_capabilities` flag. Entities have no `entity_type`.

```mermaid
erDiagram

ENTITY {
    string  name
    string  description
    string  mission
    url     reference_link
    string  entity_type
}

ASSET {
    string  name
    string  description
    string  business_value
    string  type
    url     reference_link
    json    security_objectives
    json    disaster_recovery_objectives
    json    security_capabilities
    json    disaster_recovery_capabilities
    boolean inherit_objectives
    boolean inherit_capabilities
}

ASSET_RELATION {
    string  description
    asset   source
    asset   destination
    string  relation_type
    string  asset_type
    json    security_objectives_propagation
    json    disaster_recovery_objectives_propagation
}

```

- entity_type indicates if this is a legal entity, a natural person or none of this (e.g. a division/branch of another entity).
- relation_type can be DEPENDS_ON | HAS_ACCESS | LOCATED_IN
- asset_type can be PRIMARY | SUPPORT | LOCATION | IDENTITY
- if inherit_objectives is true, then the objectives are calculated from the ascendant assets, and local objectives are ignored.
- if inherit_capabilities is true, then the capabilities are calculated from the descendant assets, and local capabilities are ignored.

#### Migration

The new model is a superset of the current model, so it is possible to migrate properly.
- parent relations are transformed into explicit asset relations
- overridden_children_capabilities are mapped to security_objectives_propagation and disaster_recovery_objectives_propagation
- inherit_objectives = true for supporting assets, false for primary assets
- inherit_capabilities = true for primary assets, false for supporting assets (TBC)

## DORA support

### Objective

- generate ROI report following https://www.eba.europa.eu/activities/direct-supervision-and-oversight/digital-operational-resilience-act/preparation-dora-application
- generate Incident reports: https://www.bafin.de/SharedDocs/Downloads/EN/Anlage/dl_DORA_Incident_reporting_Template.html
- Generate threat reports (not in MVP)

### ROI

- The ROI shall be based on the following objects:
  - critical functions -> assets with a boolean flag "critical function"
  - entities: add required parameters in entities:
    - LEI (if available)
    - EU ID (if relevant, LEI not available)
    - ...
  - contracts between entities (new object)
- The ROI is a zip file with simple content, mainly CSV files
- Good description of the zip content here: https://www.centralbank.ie/docs/default-source/regulation/dora-templates/guide-to-submitting-dora-registers-on-the-central-bank-of-ireland-portal.pdf
- The content of the CSV files is well described in the XLS template, which provides all the possible values for dropdown menus: https://github.com/lesleyxyz/dora-register-of-information/blob/main/unprotected_XLS%20Master%20Template%20DORA%20RoI%20dryrun.xlsx

### Incident reports

- Reports are in XLSX
- the format of reports is well described by the xlsx template: https://www.bafin.de/SharedDocs/Downloads/EN/Anlage/dl_DORA_Incident_reporting_Template.html
- Missing fields shall be added in the incident data model to generate the various reports

### Implementation

- Critical functions: assets have a boolean flag `is_business_function`, and the fields `dora_licenced_activity`, `dora_criticality_assessment`, `dora_criticality_justification` and `dora_discontinuing_impact`.
- Entities: the identifiers (LEI, EU ID...) are in the json field `legal_identifiers`. Entities also have a country, a currency, a parent entity, and the fields `dora_entity_type`, `dora_entity_hierarchy`, `dora_assets_value`, `dora_competent_authority` and `dora_provider_person_type`.
- Contracts between entities: object `Contract` of the `tprm` application, with a provider entity, a beneficiary entity, solutions, and an optional overarching contract.
- Solutions carry the DORA fields describing the ICT service (`dora_ict_service_type`, `dora_substitutability`, `dora_has_exit_plan`...).
- Incident reports: the fields required by the reports are not added to the incident itself, they are in a dedicated object `DoraIncidentReport` of the `resilience` application, linked to the incident.
