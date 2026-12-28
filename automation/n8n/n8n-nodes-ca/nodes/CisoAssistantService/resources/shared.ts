import type { INodeProperties } from "n8n-workflow";

export const sharedFields: INodeProperties[] = [
  {
    displayName: "ID",
    name: "id",
    type: "string",
    required: true,
    default: "",
    displayOptions: {
      show: {
        operation: ["get"],
      },
    },
    description: "UUID of the object to retrieve",
  },
  {
    displayName: "Folder UUID (Optional)",
    name: "folderIdFilter",
    type: "string",
    displayOptions: {
      show: {
        resource: [
          "domain",
          "perimeter",
          "asset",
          "audit",
          "riskAssessment",
          "incident",
          "vulnerability",
          "appliedControl",
          "taskOccurrence",
          "taskDefinition",
          "findingsAssessment",
          "finding",
          "securityException",
          "evidence",
          "entity",
          "entityAssessment",
          "rightRequest",
          "dataBreach",
          "riskScenario",
        ],
        operation: ["list"],
      },
    },
    default: "",
    placeholder: "domain-uuid-here",
    description: "Filter results by folder (domain) UUID",
  },
  {
    displayName: "Perimeter UUID (Optional)",
    name: "perimeterIdFilter",
    type: "string",
    displayOptions: {
      show: {
        resource: ["audit", "riskAssessment", "findingsAssessment"],
        operation: ["list"],
      },
    },
    default: "",
    placeholder: "perimeter-uuid-here",
    description: "Filter results by perimeter UUID",
  },
  {
    displayName: "Additional Fields",
    name: "additionalFields",
    type: "collection",
    default: {},
    placeholder: "Add Field",
    displayOptions: {
      show: {
        resource: ["asset"],
        operation: ["create"],
      },
    },
    options: [
      {
        displayName: "Owner UUIDs",
        name: "owner",
        type: "string",
        default: "",
        placeholder: "actor-uuid-1,actor-uuid-2",
        description: "Comma-separated UUIDs of the owners (users or teams)",
      },
    ],
  },
];
