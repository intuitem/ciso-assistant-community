---
description: Choose how people answer a quick form, a page at a time or one question at a time
---

# Quick form answering modes

A [quick form](../concepts/quick-forms.md) can be answered in two ways:

- **Classic** shows a page of questions at a time.
- **Modern** shows one question at a time, full screen, with a summary to check before submitting.

The mode only changes how the form looks to the person answering it. Questions, scoring, outcomes and review are the same in both, and drafts keep their answers when you switch. Once a request is submitted, everyone sees it in the classic view, reviewers included.

{% hint style="info" %}
Quick forms need the **Forms and Requests** feature flag. See [Feature flags](../configuration/settings/feature-flags.md).
{% endhint %}

## Which one to pick

| | Classic | Modern |
|---|---|---|
| **Good for** | Long texts, copying from another document, comparing related answers | Single choices, short forms, answering on a phone |
| **Keep in mind** | Long pages are harder to follow on a phone, and there is no summary before submitting | More steps when a form has many text questions, and earlier answers are not on screen while answering |

## Set the default for the instance

1. Go to **Extra > Settings** and stay on the **General** tab.
2. Under **Workspace & interface**, set **Quick forms: default answering mode** to **Classic** or **Modern**.
3. Click **Save**.

The default is **Classic**. It applies to every form that has not picked its own mode.

## Set the mode of one form

1. Go to **Catalog > Quick forms** and open the form.
2. In **Answering mode**, pick **Classic**, **Modern**, or **Use the instance default**.

The choice is saved as soon as you click, and applies to drafts already started. You need the right to change quick forms; without it, the card is read-only.

<figure><img src="../.gitbook/assets/quick-form-answering-mode.png" alt="The Answering mode card, with the instance default selected above the Classic and Modern options"><figcaption><p>The Answering mode card of a form that follows the instance default</p></figcaption></figure>

Click **Preview** on the same page to try the form in its current mode. Nothing you answer there is saved.

## Answer a form in Modern mode

<figure><img src="../.gitbook/assets/quick-form-modern-question.png" alt="A single-choice question shown full screen, with progress bars at the top and Previous and Next at the bottom"><figcaption><p>One question at a time, with the progress of each page at the top</p></figcaption></figure>

The form opens at the first question without an answer, so you pick up a draft where you left off. Every answer is saved as you go.

- **Moving on.** After a single choice, a yes/no answer or picking a single object, the next question comes by itself. For anything else, click **Next**. An optional question shows **Skip** until you answer it.
- **Changing your mind.** Click a chosen option again to clear it.
- **Leaving a required question for later.** Click **Next**. The summary lists it as **Not answered**.
- **Jumping to another page.** Click its name in the progress bar at the top.
- **Outcomes.** What your answers lead to appears beside the question, or below it on a small screen.
- **Guidance.** If the form comes with an explanation, open it with **About this form**.

### Keyboard

| Key | What it does |
|---|---|
| **1** to **9**, then **0** for the tenth | Choose an option, or tick and untick it when several are allowed. Only the first ten options have a key |
| **Enter** | Continue |
| **Shift + Enter** | New line in a text answer |
| **Left arrow** | Previous question, when you are not typing in a field |
| **Escape** | Leave full screen. If a list or a dialog is open, that closes first |

### Full screen

Modern mode opens in full screen, without the sidebar. Click **Exit full screen** to bring the rest of the application back, and **Full screen** to hide it again. Your browser remembers the choice.

### Check your answers

After the last question, **Check your answers** lists everything by page. Optional questions you passed show **Skipped**, and required ones show **Not answered**.

Click an answer to change it, then **Back to your answers** to return to the list. If the change brings up a new question, you go through that one first.

**Submit** becomes available once every required question on every visible page is answered.

<figure><img src="../.gitbook/assets/quick-form-modern-summary.png" alt="The Check your answers screen, with answered, Skipped and Not answered questions grouped by page"><figcaption><p>Submit stays disabled while required questions are not answered</p></figcaption></figure>
