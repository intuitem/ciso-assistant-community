---
description: Fine-grained permissions management
---

# Custom roles

{% hint style="info" %}
**Enterprise (PRO) feature** — ships in the Enterprise edition and is not reachable on the community edition.
{% endhint %}

Custom roles allow you to refine access control when very specific permissions need to be granted to a user.

In CISO Assistant, **domains are the primary mechanism for restricting access**. Custom roles should only be created when domain-based restrictions are insufficient.

Keep in mind that custom roles increase IAM complexity and make access reviews more difficult. In most cases, the default roles are sufficient.

## Audit access: respondent or auditor view

A role with **View audit** but without **See all requirements (auditor view)** gives its holders the respondent view, even when they are internal users. In the domains where the role applies, they:

- see only the audits and requirements assigned to them, with the fields each audit shows to respondents
- don't see evidence and tasks linked only to requirements assigned to other people
- don't see comments on findings, including the ones they post themselves

Permissions from all the roles a user holds in a domain add up: if another role gives them **See all requirements (auditor view)** there, they get the auditor view.

For a role meant to review or manage audits, select both permissions. See [IAM model](iam-model.md) for how the two fit together.

## [Custom roles for CISO Assistant](https://app.guidde.com/playbooks/7f23K23PveNou6UuXdYRFe)

{% embed url="https://app.guidde.com/share/playbooks/7f23K23PveNou6UuXdYRFe" %}

Learn how to create and customize roles such as DPO and OPS within your organization

#### Sign in as an Admin on your CISO Assistant instance and follow the steps below.

#### 1. Introduction

This guide walks you through setting permissions and assigning user groups to streamline your CISO Assistant's role management.

![Introduction](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2F7f23K23PveNou6UuXdYRFe%2FwnYkQJKg93YsBNv3CKitCs_doc.png?alt=media\&token=42671f9e-75f0-431c-8c01-8eb22f15b73f)

#### 2. Click "Organization"

Navigate to the Organization section to begin managing your team's roles.

![Click 'Organization'](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2F7f23K23PveNou6UuXdYRFe%2FrMj8Xo1M7VvRRH1nhSGPaL_doc.png?alt=media\&token=7db21585-d2f4-4a31-af29-05e51ce0e9ab)

#### 3. Click "Roles"

Access the Roles tab to view and modify existing roles.

![Click 'Roles'](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2F7f23K23PveNou6UuXdYRFe%2Fnx6uqAfWS4UpSJaXb4XS6y_doc.png?alt=media\&token=ab6471a4-8d92-476d-85b4-dff27a6b236a)

#### 4. Click here

Initiate creating a new role by selecting the option to add one.

![Click here](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2F7f23K23PveNou6UuXdYRFe%2Fu4pnb6JZiETk1QRq8YBBHB_doc.png?alt=media\&token=127dff99-1595-4aa1-accc-8a302416f983)

#### 5. Fill "DPO"

Enter the name for the new role, such as 'DPO', to define its identity.

![Fill 'DPO'](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2F7f23K23PveNou6UuXdYRFe%2FeiAs2oknkSqFcCZnD9T6DA_doc.png?alt=media\&token=e57e0070-f7f8-4032-b9a5-79ac2e89f943)

#### 6. Click "Save"

Save the newly created role to confirm its addition to your organization.

![Click 'Save'](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2F7f23K23PveNou6UuXdYRFe%2FqEMywg5A9nydosdQyFDp23_doc.png?alt=media\&token=60d9ddf9-8cc6-4d51-9650-0e8072863987)

#### 7. Click here

Open the permissions settings for the new role to customize access.

![Click here](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2F7f23K23PveNou6UuXdYRFe%2FaKU7Y44SueUWfeWJdnaPCE_doc.png?alt=media\&token=6c4b6ad1-5afe-41c1-9f66-03b94e0cdb3b)

#### 8. Click here

Expand the permissions list to view all available options.

![Click here](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2F7f23K23PveNou6UuXdYRFe%2F4kWhWgexAGJLWYomibaUTx_doc.png?alt=media\&token=0406f493-2a2b-42e0-bfb7-af6bfc99d35d)

#### 9. Click "Select all"

Select all permissions to grant comprehensive access to the role.

![Click 'Select all'](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2F7f23K23PveNou6UuXdYRFe%2FiRRBWXmDTBqAHuQAaNg5jP_doc.png?alt=media\&token=80b91673-5797-4f7a-880a-1c758f247fad)

#### 10. Click "Save"

Save the permission settings to apply them to the role.

![Click 'Save'](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2F7f23K23PveNou6UuXdYRFe%2FgcWc2GvhcBj96BZfJwec97_doc.png?alt=media\&token=031d0ccf-ecf4-48ee-97e1-ead20bdede1c)

#### 11. Click here

Start creating another role by selecting the add role option again.

![Click here](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2F7f23K23PveNou6UuXdYRFe%2Fizvv6KF2fYARssWo9vtyn6_doc.png?alt=media\&token=c3ff724e-b320-4cb8-b91f-26d1564303de)

#### 12. Fill "OPS"

Name this role, for example 'OPS', to specify its function.

![Fill 'OPS'](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2F7f23K23PveNou6UuXdYRFe%2F8X96caRmPoZJrxDe6bTJoW_doc.png?alt=media\&token=22d3385a-edbf-4427-8997-dca1c85817fb)

#### 13. Click "Save"

Save the role to add it to your organization's role list.

![Click 'Save'](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2F7f23K23PveNou6UuXdYRFe%2FhuRLiX6fS2DZRzqzRtoZor_doc.png?alt=media\&token=7664c9ca-6be2-4be8-aa04-9e8d0be89cd6)

#### 14. Click here

Access the permissions for the newly created role to tailor its access.

![Click here](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2F7f23K23PveNou6UuXdYRFe%2Fw1ENQ4gToEn5tH3cXAxwDJ_doc.png?alt=media\&token=f3cf0d8e-7f79-4b1f-a727-0a941b777352)

#### 15. Click here

Open the detailed permissions menu to adjust specific controls.

![Click here](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2F7f23K23PveNou6UuXdYRFe%2F91dqENkcgEYuYFiaJQxxpA_doc.png?alt=media\&token=ed348940-af4f-43b3-87e7-fbffd256592c)

#### 16. Click here

Select the option to edit applied controls for fine-tuning.

![Click here](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2F7f23K23PveNou6UuXdYRFe%2FvVNqQoccK6KwYRqkvpJZyU_doc.png?alt=media\&token=074fab87-27ef-4655-ab6c-89dfee3cda2e)

#### 17. Click "Edit applied control"

Modify the applied control by entering a specific control number, such as '205'.

![Click 'Edit applied control'](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2F7f23K23PveNou6UuXdYRFe%2F87us27VrHLscP2hvTEieP9_doc.png?alt=media\&token=fbcea738-5e52-46a7-832d-28db60b2207b)

#### 18. You can select an individual permission

Confirm the changes made to the applied control settings.

![Fill '205'](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2F7f23K23PveNou6UuXdYRFe%2F7C97612f9A2rqtufCt3kR3_doc.png?alt=media\&token=cc15debb-0296-46d1-b75b-9ec3aa745afe)

#### 19. Click here

View the applied control details to verify the configuration.

![Click 'View applied control'](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2F7f23K23PveNou6UuXdYRFe%2F3gVdCzVfTKDL9C78ESMx62_doc.png?alt=media\&token=4ee96704-e9d3-4d2e-be25-d9b4c8dca631)

#### 20. Click here

Update the applied control with another control number, like '207', if needed.

![Fill '207'](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2F7f23K23PveNou6UuXdYRFe%2F15f9pvZ8UbJQND1HJkQkZU_doc.png?alt=media\&token=e7488704-51d9-4acf-be9a-cf01fc134e28)

#### 21. Click here

Return to the permissions overview to continue adjustments.

![Click here](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2F7f23K23PveNou6UuXdYRFe%2Fx8A3eVUcyMT75GSbEBgyBT_doc.png?alt=media\&token=55979602-f00c-4bf6-97e6-d9c757890a05)

#### 22. Or you can click "Select all"

Select all permissions to ensure full access for the role.

![Click 'Select all'](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2F7f23K23PveNou6UuXdYRFe%2FrAWavVEAzqpMvej5ksqjBw_doc.png?alt=media\&token=82d775d8-3c87-4807-be49-56b39d431ff2)

#### 23. Click "Save"

Save all permission changes to finalize the role's capabilities.

![Click 'Save'](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2F7f23K23PveNou6UuXdYRFe%2FfoEBie64u2kv9yrUZHCPTV_doc.png?alt=media\&token=10c75342-20d0-4f61-940d-24ff005fcbb7)

#### 24. Click "User groups" to see your newly added roles

Switch to the User Groups section to manage group memberships.

![Click 'User groups'](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2F7f23K23PveNou6UuXdYRFe%2FjfSMJn82Nq8bpjpo4hZMap_doc.png?alt=media\&token=6d2bbf00-75ff-46a9-94c1-19471df2b14c)

#### 26. Click "Users"

Navigate to the Users tab to assign roles to individuals.

![Click 'Users'](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2F7f23K23PveNou6UuXdYRFe%2FwiJ4keVFk6TVmzwDnF5Rc5_doc.png?alt=media\&token=69648549-4b5b-4336-8c7a-1a32445c2793)

#### 27. Click here

Select a user to modify their group memberships and roles.

![Click here](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2F7f23K23PveNou6UuXdYRFe%2F7VW3HNkyw6pkjTW4mJpxoV_doc.png?alt=media\&token=2d0e4ae5-a982-4332-ba1b-f2a2a33c38d5)

#### 28. Click here

Open the user's group assignment settings to begin editing.

![Click here](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2F7f23K23PveNou6UuXdYRFe%2F34349qSmktx8uiYXXBhmAY_doc.png?alt=media\&token=af55bde5-a272-4633-9459-53e6eceb0206)

#### 29. Fill "OPS"

Enter the role name, such as 'OPS', to assign it to the user.

![Fill 'OPS'](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2F7f23K23PveNou6UuXdYRFe%2Fn8w6ZJqwZxSWtg2J8WEbwd_doc.png?alt=media\&token=83c622ba-06d7-4e65-b140-f8f6f2d52b17)

#### 30. Click "ACME - OPS"

Choose the corresponding user group, like 'ACME - OPS', for the role.

![Click 'ACME - OPS'](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2F7f23K23PveNou6UuXdYRFe%2FeBtNj6pz8AtXxBYd7MJ3wJ_doc.png?alt=media\&token=b0dece3e-28e1-4a98-bec8-ad279f49f3ae)

#### 31. Fill "DPO"

Input another role name, for example 'DPO', for additional assignments.

![Fill 'DPO'](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2F7f23K23PveNou6UuXdYRFe%2FaFgEaQ5WbHFfdq4DMuro88_doc.png?alt=media\&token=30e1c040-fd96-4097-acf2-4c3b05bcfdb3)

#### 32. Click "Global - DPO"

Select the matching user group, such as 'Global - DPO', for this role.

![Click 'Global - DPO'](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2F7f23K23PveNou6UuXdYRFe%2F4Sa6b7MBZhxWqvwCc9oZVy_doc.png?alt=media\&token=507fdcf4-f8a3-4554-aeaf-f9ea568f4bbc)

#### 33. Pick your user groups

Review all assigned user groups and roles to ensure accuracy.

![](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2F7f23K23PveNou6UuXdYRFe%2FrnEkFxrhMiufAHdv8uugBd_doc.png?alt=media\&token=4c286427-a124-4fc2-b1cb-c4541d058be2)

#### 34. Click "Save"

Save the user group and role assignments to complete the process.

![Click 'Save'](https://static.guidde.com/v0/qg%2FJ0RVKao966SmT5uQXRHVpcgc2yd2%2F7f23K23PveNou6UuXdYRFe%2FocxFxLr5VBN52BxtgAUTCF_doc.png?alt=media\&token=3fa56405-a8a0-4994-9e2e-63908c08c205)

This guide detailed how to create and configure custom roles like DPO and OPS, assign comprehensive permissions, and manage user group memberships effectively. It ensures your organization’s roles are tailored and users are properly assigned for optimal access control.
