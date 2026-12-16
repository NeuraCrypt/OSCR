---
path: /authors/guide/
title: Guide for authors
lede: What to prepare before you submit, and what each step of the review asks of you.
crumbs: For authors|/authors/;Guide for authors|/authors/guide/
draft: no
---
## Before you submit

You need:

- an ORCID iD, to sign in;
- the paper, as a PDF or DOCX file of at most 20 MB;
- the link to the code's public repository on GitHub, GitLab, Bitbucket or Codeberg;
- the paper's DOI if it is published.

You must be one of the paper's authors, and the paper and its code must be yours to submit. The repository must stay public during the review.

A person can have at most 3 submissions open at the same time, and can submit at most 5 papers a day.

## Make the review easier

The machine looks for eleven settings in the paper and in the code, such as the filters, the epoch window and the significance threshold. The list is in [the review standard](/standard.html). The review goes faster when:

- the Methods state each setting with its value and its unit;
- the code sets each value once, with a clear name;
- the README says which script makes which figure or result;
- the README says which software versions were used.

## The email address, if you give one

The submission form asks for an email address, and you may leave it empty. If you give one, you receive three messages at most: the submission is received, the findings are ready, the report is published. The address is deleted after the last message. Without an address, you follow everything in [your account](/account.html).

## Answering the findings

Each finding shows a setting, the value the paper states, the value the code sets and the evidence. For each finding, you can write:

- what the code really does;
- a fix you made in your own repository, with the new commit;
- why a difference does not change a result.

You have 14 days. Your answers are given to the reviewers and are published with the report.

## During the review

The reviewers work alone and do not contact you. You do not see their names until the report is published.

## After publication

The report never changes. You may still fix your code. You may then ask for a new review of the new commit, which becomes a new report. You may also [appeal](/policies/appeals/) if you think a report rests on a mistake.
