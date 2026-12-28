import type { IDataObject } from "n8n-workflow";
import type { IResourceContext } from "../types";
import { BaseResourceHandler } from "./BaseResourceHandler";

/**
 * Handler for right request operations (Privacy/GDPR)
 */
export class RightRequestHandler extends BaseResourceHandler {
  protected getEndpoint(): string {
    return "privacy/right-requests";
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
      description: this.getParameter<string>("rightRequestDescription", ""),
      request_type: this.getParameter<string>("rightRequestType", ""),
      status: this.getParameter<string>("rightRequestStatus", ""),
      due_date: this.getParameter<string>("rightRequestDueDate", ""),
      observation: this.getParameter<string>("rightRequestObservation", ""),
    };
  }

  private async create(): Promise<IDataObject> {
    const body = this.buildBody(
      {
        folder: this.getParameter<string>("folderId"),
        name: this.getParameter<string>("rightRequestName"),
        requested_on: this.getParameter<string>("rightRequestRequestedOn"),
      },
      this.commonFields(),
    );

    return this.createResource(body);
  }

  private async update(): Promise<IDataObject> {
    return this.updateResource(
      this.getParameter<string>("rightRequestId"),
      this.buildUpdateBody(this.commonFields()),
    );
  }

  private async getByNameOp(): Promise<IDataObject> {
    return this.getByName(this.getParameter<string>("rightRequestName"), {
      folder: this.getParameter<string>("folderId"),
    });
  }

  private async list(): Promise<IDataObject> {
    const folderIdFilter = this.getParameter<string>("folderIdFilter", "");
    return this.listResources(folderIdFilter);
  }
}
