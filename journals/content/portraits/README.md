# Cohort portraits

Each cohort of reviewers is named after a scientist who died long ago. Its portrait can be shown on the
reviewers' page, on one condition: the picture is in the **public domain** (or CC0), and someone checked it by
hand on Wikimedia Commons.

For a cohort whose id is `ramon-y-cajal`, add two files here:

- `ramon-y-cajal.jpg`: the picture, at most 400 pixels wide;
- `ramon-y-cajal.json`:

```json
{
  "name": "Santiago Ramon y Cajal",
  "file": "ramon-y-cajal.jpg",
  "licence": "public domain",
  "credit": "Photograph, about 1899, author unknown, public domain",
  "source": "https://commons.wikimedia.org/wiki/File:..."
}
```

The build refuses a portrait without a public-domain or CC0 licence, a Commons source or its picture file.
No portrait has been checked yet.
