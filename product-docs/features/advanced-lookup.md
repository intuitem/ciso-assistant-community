---
description: Pick the objects of a form field from a large table with filters, search and sorting, instead of scrolling a dropdown
---

# Advanced lookup

A dropdown is fine for picking one of five risk matrices. It is not for picking twelve applied controls out of three hundred. For that, form fields that pick objects offer an **advanced lookup**: a large dialog that shows the objects as a table, with the filters and columns of their list page, and lets you compose the field's value there.

The dropdown keeps working as before. The lookup is a second way to fill the same field.

## Where it appears

A small table icon sits inside the field, at its right edge, with the tooltip **Advanced lookup**.

<figure><img src="../.gitbook/assets/advanced-lookup-button.png" alt=""><figcaption><p>The Add incident form: every field that picks objects, such as Assets (1), has the lookup icon at its right edge; Labels, where you can type a new value, does not</p></figcaption></figure>

The icon shows on every form field that picks **objects** (assets, applied controls, entities, users and teams, reference controls, audits…), whether the list is long or short, and whether the field holds several objects or one.

It does not appear on fields with fixed choices such as status or severity, on fields where you can type a new value such as labels, on the domain selector, or on the filters of a table.

## Finding objects

The dialog is titled after the field. Its table lists the same objects the dropdown would offer: the lookup does not widen what a field accepts, and it only lists objects you can view.

<figure><img src="../.gitbook/assets/advanced-lookup-multi.png" alt=""><figcaption><p>The lookup opened from Assets: filters on the left, three assets ticked, and the count repeated on Selection and Apply</p></figcaption></figure>

- **Columns** are those of the object's list page, so a reference, a status or a domain is there to tell two similar names apart. Values show as plain text.
- **Filters** opens a side rail with the filters of that list page: domain, status, labels, dates and so on. A count on the button shows how many are active, and **Reset filters** clears them. See [Filtering](working-with-tables.md#filtering) for how each filter behaves.
- The **search box** searches the objects by text, as on the list page.
- Click a **column header** to sort; click again to reverse, and a third time to go back to the default order. Columns that hold several values per row cannot be sorted, [for the same reason as in tables](working-with-tables.md#why-some-columns-arent-sortable).
- **Rows per page** (25, 50 or 100) and the arrows at the bottom page through the results.
- Drag the right edge of a **column header** to resize the column, and double-click it to reset, [as in tables](working-with-tables.md#resizing-columns).

Filters, sort and page size apply to the open lookup only. They are not remembered, and they do not change the filters of the list page. Column widths are the exception: the lookup remembers them for each kind of object, in your browser, separately from the list page.

## Picking several objects

On a field that holds several objects, each row has a checkbox. Click a row to tick or untick it; the checkbox in the header ticks the whole page.

Your picks are **kept while you search, filter and change page**, so you can gather objects from several searches in one go. The switch next to the search box shows where you stand:

- **All** is the table of objects.
- **Selection (N)** lists what is picked so far, including what the field already held when you opened the lookup. Remove an item with its **×**. The search box then searches within the selection.

## Picking one object

On a field that holds a single object, rows have a radio button and picking another row replaces the pick. The current pick shows as a chip next to the search box; on an optional field, the chip's **×** empties the field.

<figure><img src="../.gitbook/assets/advanced-lookup-single.png" alt=""><figcaption><p>The lookup opened from Reference control: the pick is highlighted in the table and shown as a chip next to the search box</p></figcaption></figure>

Double-click a row to pick it and apply in one gesture.

## Applying or cancelling

Nothing changes in the form until you click **Apply**. **Cancel**, the close button, a click outside the dialog and the Escape key all close the lookup and leave the field as it was.

Escape closes one thing at a time: an open filter dropdown first, then a search text, and only then the lookup. It never closes the form underneath.

Applying fills the field; the object itself is saved when you save the form.

## Assignees: users, teams and entities

Fields that take an assignee or an owner, such as **Assigned to**, list users, teams and entities together. Their lookup has a **Type** filter with **User**, **Team** and **Entity**, and a **Type** column, so you can narrow the list to teams only, for instance.

{% hint style="info" %}
Entities are only offered as assignees when **Allow assignments to entities** is switched on in the general settings. When it is off, filtering on **Entity** returns nothing.
{% endhint %}

## Related

- [Working with tables](working-with-tables.md): the filters, sorting and paging the lookup borrows
- [Labels](labels.md): one of the filters available on most objects
