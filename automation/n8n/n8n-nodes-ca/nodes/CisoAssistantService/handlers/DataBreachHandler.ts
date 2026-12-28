import type { IDataObject } from "n8n-workflow";
import type { IResourceContext } from "../types";
import { BaseResourceHandler } from "./BaseResourceHandler";

/**
 * Handler for data breach operations (Privacy/GDPR)
 */
export class DataBreachHandler extends BaseResourceHandler {
  protected getEndpoint(): string {
    return "privacy/data-breaches";
  }

  public async execute(
    operation: string,
    context: IResourceContext,
  ): Promise<IDataObject> {
    this.context = context;

    try {
      switch (operation) {
        case "create":
          return await this.create();
        case "getByName":
          return await this.getByNameOp();
        case "list":
          return await this.list();
        case "update":
          return await this.update();
        default:
          throw new Error(`Unknown operation: ${operation}`);
      }
    } catch (error) {
      return this.handleError(error, operation);
    }
  }

  /** Fields shared by create and update; "" means unset */
  private commonFields(): IDataObject {
    return {
      description: this.getParameter<string>("dataBreachDescription", ""),
      breach_type: this.getParameter<string>("dataBreachType", ""),
      risk_level: this.getParameter<string>("dataBreachRiskLevel", ""),
      status: this.getParameter<string>("dataBreachStatus", ""),
      observation: this.getParameter<string>("dataBreachObservation", ""),
    };
  }

  private async create(): Promise<IDataObject> {
    const body = this.buildBody(
      {
        folder: this.getParameter<string>("folderId"),
        name: this.getParameter<string>("dataBreachName"),
        discovered_on: this.getParameter<string>("dataBreachDiscoveredOn"),
      },
      {
        ...this.commonFields(),
        affected_subjects_count: this.getParameter<number>(
          "dataBreachAffectedSubjectsCount",
          0,
        ),
      },
    );

    return this.createResource(body);
  }

  private async update(): Promise<IDataObject> {
    const count = this.getParameter<number>(
      "dataBreachAffectedSubjectsCount",
      0,
    );
    const body = this.buildUpdateBody({
      ...this.commonFields(),
      // shortcut: 0 (the default) means "no change", so a count can't be reset to 0 here
      ...(count > 0 && { affected_subjects_count: count }),
    });

    return this.updateResource(this.getParameter<string>("dataBreachId"), body);
  }

  private async getByNameOp(): Promise<IDataObject> {
    return this.getByName(this.getParameter<string>("dataBreachName"), {
      folder: this.getParameter<string>("folderId"),
    });
  }

  private async list(): Promise<IDataObject> {
    const folderIdFilter = this.getParameter<string>("folderIdFilter", "");
    return this.listResources(folderIdFilter);
  }
}
