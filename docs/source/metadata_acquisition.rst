====================
Metadata Acquisition
====================

.. only:: live

   *So far this page covers the stimulus labels. The other metadata will be
   described in an upcoming documentation update.*

.. only:: dev

   .. todo::

      Introductory narrative (2-3 sentences): What metadata was collected or
      computed for the stimuli beyond basic image properties? Why is this
      metadata useful (e.g., for controlling confounds, building feature spaces,
      analyzing category structure)?

   Image-level Metadata
   ====================

   .. todo::

      Document all metadata fields that were collected or computed per image.
      For each field or group of fields, describe:

      - What it is and how it was obtained (manual annotation, automated tool,
        model extraction, database lookup)
      - Software / model / API used (with version)
      - Units or value range

      Candidate metadata categories to cover:

   Low-level Visual Properties
   ---------------------------

   .. todo::

      E.g., luminance, contrast, spatial frequency, color statistics.
      How were these computed? Which tool or script?

   Semantic Annotations
   --------------------

   .. todo::

      E.g., object categories, scene types, number of objects, animacy.
      Were these human-annotated, from an existing dataset (COCO, ImageNet
      labels), or model-derived?

      Partly covered in :ref:`metadata-stimulus-labels` below: object labels
      and their categories, chosen by models and confirmed in two human rating
      studies. Still open: scene types, number of objects, animacy.

   Model-derived Features
   ----------------------

   .. todo::

      E.g., CLIP embeddings, DNN feature vectors, caption embeddings.
      Which models and layers? How are they stored (separate files, columns in
      stimuli.tsv)?

   Other Metadata
   --------------

   .. todo::

      Any other metadata: image source/provenance, licensing info per image,
      NSFW scores, aesthetic scores, etc.

.. _metadata-stimulus-labels:

Stimulus Labels
===============

Every stimulus image carries ranked labels from one label dictionary (see the
:doc:`Stimulus Labels page <stimulus_labels>`). The labels of the natural
images were chosen by models from the images and their 3 to 5 captions, and
then supplemented, confirmed and ranked in two human rating studies. The abstract images got
their own labels from the authors.

Label dictionary
----------------

The dictionary combines three word sources: the 1,854 THINGS concepts, the 80
MSCOCO categories and words from the 78,140 human captions of the images (3
or 5 per image). spaCy found the nouns in the captions, and WordNet joined
them into compounds such as fire truck and gave each noun a word sense.
Rules then merged spelling variants, synonyms and compounds that name the
same thing, using how similar their images looked to SigLIP 2 where the
words alone could not decide.

Of the 4,160 words left, 1,853 were already THINGS concepts or MSCOCO
categories. Human raters checked the other 2,307 on a web page with example
images. They accepted 587 and named 398 other words in comments, for
example sneaker in place of brand names. The aim was one label per thing or
concept, avoiding pairs such as carpet and rug, without losing distinct
meanings. The first dictionary held all THINGS concepts and MSCOCO
categories and every accepted or named word, curated by hand: 2,810 labels,
955 of them caption words. Two columns give the categories of each label:
the THINGS categories, and categories that lab members, mostly the authors,
gave to all other labels in the style of the THINGS categories.

While the images were labeled by the model and in the first human rating
study, 47 labels were added, making 2,857 labels in total for all natural
concepts. The authors added 129 words for the abstract images (word source
``author``), which gives the 2,986 labels of the released dictionary.

Model labels
------------

For each of the 24,939 natural images, an automatic pipeline first
suggested up to 30 labels from the dictionary. SigLIP 2 compared every
label with the whole image and with object regions from SAM 3 segmentation
masks, and labels named in the captions of the image got extra weight.
Claude Opus 5.5 then looked at each image with the full dictionary and
each image's 30 suggestions, and chose up to 10 labels for what is clearly
visible, with the most important first. On 48 test images with reference
labels from the authors, it found 93% of the essential labels among its 10,
against 81% for the pipeline alone. Where it chose fewer than
10 labels, the open places were filled from the pipeline's list and marked
as fills (25.7% of all places). The authors then reviewed the lists and
changed 408 images by hand. The first 5 labels of each image went into the
first rating study.

First rating study
------------------

Raters on CloudResearch Connect saw each natural image with its first 5
model labels in random order and added up to 3 dictionary labels for what
was still missing, using a search box that suggested dictionary labels by
spelling and by meaning. Each task held 15 images, 5 of which were designed
to serve as quality checks: one or two of the shown labels had been taken
out and replaced by a lower ranked model label, and the rater had to add
the missing label back. Each image was checked by at least two raters, and
by a third when the checks suggested that both were unreliable. Every one
of the 24,939 images was seen by at least one rater whose task passed
review, for at least 4 seconds.

Without duplicates, raters added 47,063 new labels to the images. After
this study an image carried its first 5 model labels plus the model labels
shown in place of a check label (i.e., labeled by ``model``), and also
every label a rater added (i.e., labeled by ``rater``). Raters could
optionally leave label suggestions in the search box that were not yet in
the dictionary. The authors reviewed them and added 11 as new labels (word
source ``rater``). In total, the natural images carried 193,122 labels
after this study.

Second rating study
-------------------

The second study, also on CloudResearch Connect, was a captcha task. Each
screen showed one label above a grid of up to 20 images, and raters clicked
every image that showed the label. A task held 30 screens. A quarter of the
images on each screen had a known answer: images that certainly do not
carry the label, some far from it in content and some close to it, and one
gold image that certainly does. Every image and label pair from the first
study was shown to 4 raters.

The known answers sorted each task into good, bad or cheating. Answers from
tasks classed as cheating were left out, which left every pair with 2 to 4
answers (4 for 88% of the pairs). From the share of raters who clicked the
image, each label gets its seen by value, which is seen by most (75% or
more), seen by half (50 to 74%), seen by few (above 0 and below 50%) or
seen by none (no click). The labels of an image are ranked by seen by,
then by share, then by the number of raters who clicked (3 and 4 count the
same), and then by who labeled the image (the model's first 5 labels in
model order, then rater labels, then the other model labels).

Abstract images
---------------

The 113 abstract images are 10 Gabor patterns, 21 visual illusions (seven
illusions, each as original, control and positive version) and 82 shapes,
25 of them from the Deep Image Reconstruction study (Shen et al., 2019).
The dictionary had almost no words for them, so they were left out of the
model labels and the rating studies. Instead, the authors labeled every
image with up to 10 words in order of importance, seeing the image and its
5 captions. The 1,130 abstract labels use 151 different words, 129 of them
new to the dictionary (word source ``author``), each with one category: abstract
concept, shape, symbol, illusion or color. Four of them name the stimulus
set, not what the image shows: deeprecon, positive control, negative
control and comparison.

Corrections to the THINGS categories
------------------------------------

The THINGS categories come from the THINGS concept table, with two kinds of
corrections. In the THINGS table, 18 concepts carry the categories of the
concept in the row next to them. For example, the table lists
``hot-air balloon`` under drink, which is the category of
``hot chocolate``. It lists ``hot chocolate`` under aircraft and vehicle.
In this dictionary they have the right categories:
``hot-air balloon`` is under aircraft and vehicle, and ``hot chocolate``
under drink. A category that the table lists twice for a concept is listed
once. For 22 more concepts, a THINGS category that does not fit the images
of the label was removed or replaced, for example ``keyboard (computer)``
under musical instrument. The same check changed 8 of the other
categories. The THINGS category human is called ``person`` here
(``baby``, ``boy``, ``girl``, ``man`` and ``woman``), the same category
that the authors gave to the other labels of single persons. The label
``person`` itself and the labels for groups of people are under
``people``.

.. only:: dev

   Metadata File Format
   ====================

   .. todo::

      Where does the metadata live? Is it all in
      ``stimuli/task-images_metadata.csv``, or
      are there separate files for different metadata types (e.g., embeddings
      as .npy)? Document file paths and formats.

      Cross-reference :doc:`stimulus_data` for the full stimulus file
      organization.
