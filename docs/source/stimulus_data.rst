============
Stimulus Set
============

The launch-release LAION-fMRI stimulus set is a collection of
25,052 natural images shown across all five participants. The
majority were drawn from LAION-natural - a curated 120-million-image
subset of LAION-2B filtered to natural photographs (Roth & Hebart,
2025) - and were chosen by an effective-dimensionality optimisation
procedure that promotes uniform coverage of CLIP feature space.
Selection was anchored in two established neuroimaging benchmarks by
incorporating images from the Natural Scenes Dataset (NSD;
Allen et al., 2022) and from THINGS / THINGSplus (Hebart et al., 2019;
Stoinski et al., 2024). The original THINGS images additionally overlap
with the THINGS fMRI / MEG release (Hebart et al., 2023), so analyses on
the LAION-fMRI shared set can be compared against results from that
dataset as well. The shared set is supplemented with
a 371-image out-of-distribution (OOD) test set - visual illusions,
Gabor patches, shape stimuli, isolated object cutouts, and similarly unusual
configurations - intended as a stress test for encoding and decoding
models trained on the natural-image pool.

"Natural images" here means real-world photographs of scenes, objects,
and events - illustrations, graphic designs, images with applied
filters, and not-safe-for-work content were excluded during manual
quality review (see :doc:`stimulus_selection` for the full screening
criteria).

Each participant saw **6,204** unique images across 30 main sessions:
**1,492 shared** images viewed by every participant (used for noise
ceilings and cross-participant comparison) plus **4,712 subject-unique**
images sampled disjointly from the same pools. Repetition counts and
per-session scheduling are documented in :doc:`experimental_design`;
the methodology behind image selection is in :doc:`stimulus_selection`.
Supplemental sessions acquired after the main experiment expand the shared
image set to about **2,200** images; those sessions and images will be
released later and are not included in the counts below.

Stimulus Sets
=============

The shared set has four sources and the unique sets have three. The
table below names each contribution and how many repeats it receives in
the main experiment; the full selection procedure is in
:doc:`stimulus_selection`.

.. list-table:: Shared set (1,492 images viewed by every participant)
   :widths: 25 18 18 39
   :header-rows: 1

   * - Source
     - Count
     - Repetitions
     - Notes
   * - LAION-natural
     - 641
     - 12
     - Diversity-optimised photographs from the 120M LAION-natural pool
   * - THINGSplus
     - 240
     - 12
     - CC0 object photographs from the THINGSplus extension
   * - NSD
     - 240
     - 4
     - Cross-study comparability with the Natural Scenes Dataset
   * - OOD
     - 371
     - 4
     - Visual illusions, Gabor patches, isolated object cutouts, shape stimuli,
       unusual spatial configurations, gaudy patterns

.. note::

   Due to an indexing error, ``special100`` and ``special1000`` in the names
   of the 240 NSD images do not refer to the special100 and shared1000 sets
   of NSD. Use the official NSD image ID in the column ``things_nsd_id``
   instead.

.. list-table:: Subject-unique set (4,712 images per participant, sampled disjointly across the five participants)
   :widths: 25 18 18 39
   :header-rows: 1

   * - Source
     - Count
     - Repetitions
     - Notes
   * - LAION-natural
     - 4,246
     - 4
     - Each participant draws from a non-overlapping LAION pool
   * - THINGS
     - 144
     - 4
     - Object photographs from the original THINGS database; also
       present in the THINGS fMRI / MEG release
   * - THINGSplus
     - 322
     - 4
     - Additional CC0 object photographs from THINGSplus

Across all five participants the experiment encompasses **25,052
images** (1,492 shared + 5 × 4,712 unique). For cross-subject
analyses the 1,492 shared images are the natural unit of analysis; for
within-subject encoding or decoding, the full 6,204-image per-participant
set is available.

Image Format
============

All stimulus images are **1000 × 1000 px**. The archive contains
**24,921 RGB JPEGs** and **131 RGBA PNGs**. All PNGs belong to the OOD
set. They are stored as raw encoded byte arrays inside
``task-images_stimuli.h5`` in the same row order as
``task-images_metadata.csv``; the package resolves image names to rows
and decodes images on access.

The PsychoPy window used its default middle-grey background
(``color=(0, 0, 0)`` in PsychoPy's ``rgb`` colour space, equivalent to
0.5 per channel in normalized RGB). During presentation, transparent
and partially transparent PNG pixels were alpha-composited over that
background. Decoded image access reconstructs the three-channel image
shown in the scanner by default. Pass ``as_displayed=False`` to preserve
the original image mode and RGBA data:

.. code-block:: python

   import laion_fmri

   stim = laion_fmri.load_stimuli()
   name = "shared_4rep_OOD_cropped_apple.png"
   displayed_image = stim.images.get(name)                 # RGB
   original_image = stim.images.get(name, as_displayed=False)  # RGB or RGBA

The PyTorch dataset and the stacked NumPy image accessors apply this
presentation composite automatically.

Where the source image was not already square, the 1000 × 1000 region
was selected with **DeepGaze** (Kümmerer et al.): for each candidate
square crop the model predicts a fixation-density map, and the crop
maximising total predicted saliency was kept. This preserves the most
visually salient image content rather than risking truncation through a
naïve centre crop.

On the projector during scanning, the 1000 × 1000 px stimulus subtended
**roughly 9.2 × 9.2 degrees of visual angle** - see
:doc:`experimental_design` for the full presentation geometry.

OOD Test Set
============

In addition to the natural-image pool, 371 **out-of-distribution (OOD)**
images are shipped as part of the shared set, viewed by every
participant 4 times. The OOD images deliberately fall outside the LAION
distribution and are intended as a held-out test set for measuring how
well encoding and decoding models generalise beyond the training
distribution. The set covers several visually distinct subcategories:

* **Classical visual illusions** - Müller-Lyer, Ebbinghaus,
  Kanizsa-style, and similar geometric/perceptual illusions.
* **Gabor patches** - at different orientations, spatial frequencies,
  and contrasts.
* **Shape stimuli** - simple coloured shapes on plain backgrounds.
* **Cropped objects** - isolated object cutouts with transparent backgrounds
  and no scene context.
* **Unusual spatial configurations** - objects in implausible
  positions, scale violations, etc.
* **Gaudy / high-saturation patterns** - strongly chromatic
  geometric patterns far from the natural-image colour statistics.

.. figure:: _static/oodA_images.png
   :align: center
   :width: 70%
   :alt: Example OOD stimuli from the LAION-fMRI dataset

   A sample of OOD stimuli from the LAION-fMRI shared set.

See :doc:`train_test_splits` for how to use the OOD set as a held-out
test split (Method 3 of the re:vision generalization framework).

File Organization
=================

The stimulus set itself is represented by one packed image HDF5 file
and one row-aligned metadata CSV:

.. code-block:: text

   stimuli/
   ├── task-images_stimuli.h5    # raw encoded image bytes, indexed by name
   └── task-images_metadata.csv  # per-image metadata, row-aligned to the HDF5

Derived stimulus-side files, including image embeddings, captions,
object segmentations, and stimulus labels, live in the same ``stimuli/``
directory and are documented separately in :doc:`stimulus_derivatives`
and :doc:`stimulus_labels`.

Stimulus Metadata
=================

Stimulus-level metadata lives in ``stimuli/task-images_metadata.csv``.
It is the dataset-wide index for the 25,052 stimulus images: one row
per image, with row order aligned to ``task-images_stimuli.h5``.

The primary key is ``image_name``. Use it to join the metadata to the
other stimulus-side files:

* ``task-images_stimuli.h5`` stores raw encoded image bytes in the same row
  order.
* ``task-images_desc-*_embeddings.h5`` uses ``image_ids`` values that
  match ``image_name``.
* ``task-images_desc-captions.csv`` and
  ``task-images_desc-segmentations_metadata.csv`` both carry an
  ``image_name`` column.
* ``task-images_desc-labels.csv`` carries an ``image_name`` column, with
  one row per image and label (see :doc:`stimulus_labels`).
* Per-session events/trial TSV files use the same image names in their
  ``label`` column. This column holds the image name, not a stimulus
  label.

For how the metadata was collected and computed (visual properties,
semantic annotations, model-derived features), see
:doc:`metadata_acquisition`.

Core Columns
------------

.. list-table::
   :widths: 25 75
   :header-rows: 1

   * - Column
     - Meaning
   * - ``image_name``
     - Filename-style stimulus identifier and primary join key.
   * - ``dataset``
     - Source pool, e.g. LAION-natural, NSD, THINGS / THINGSplus, or OOD.
   * - ``participant``
     - Who saw the image: one participant for unique images, all five for
       shared images, separated by ``;``.
   * - ``unique_or_shared``
     - Whether the image belongs to the cross-subject shared set or to
       one participant's unique set.
   * - ``n_reps``
     - How often the image was planned to be shown to each participant,
       ``4rep`` or ``12rep``.

Since version 0.3.4, six more columns describe repetitions, duplicates and
original names. They come from a second file,
``task-images_desc-extended_metadata.csv``, and are added to the same table.

.. list-table::
   :widths: 25 75
   :header-rows: 1

   * - Column
     - Meaning
   * - ``n_reps_actual``
     - How often the image was really shown. Shared images have five numbers,
       in the order of the ``participant`` column.
   * - ``duplicate_of``
     - Names of all other images made from the same photo, or empty if there
       are none.
   * - ``duplicate_type``
     - How the image and its duplicate differ, or empty if there is none:

       | ``exact_double`` the same photo twice
       | ``crop_minor`` crops that show almost the same part of the photo
       | ``crop_major`` crops that show clearly different parts of the photo
       | ``edited_object`` an object in the photo was changed
       | ``designed_crop`` cropped version made on purpose (OOD)
       | ``designed_gaudy`` gaudy version made on purpose (OOD)

       With several duplicates, the types are in the same order as the names
       in ``duplicate_of``.
   * - ``drop_duplicates_model``
     - Whether to leave the image out for work with models:

       | ``0`` keep it
       | ``1`` leave it out, because the same participant also saw a duplicate
       | ``2`` leave it out only if you combine participants, because only
         other participants saw the duplicate
   * - ``drop_duplicates_human``
     - The same for work with humans, where only exact duplicates and minor
       crops count.
   * - ``things_nsd_id``
     - The image's name or ID in the dataset it was taken from. Empty for LAION
       and OOD images. One example for each dataset:

       | THINGS: ``sonogram_01b.jpg``
       | THINGSplus: ``lamb_chop.jpg``
       | NSD: ``46373``

You do not have to filter these columns yourself, see
:ref:`duplicates-and-repetitions`.

Loading the metadata through the package:

.. code-block:: python

   import laion_fmri

   stim = laion_fmri.load_stimuli()
   metadata = stim.metadata

   metadata[[
       "image_name", "dataset", "participant",
       "unique_or_shared", "n_reps",
   ]].head()

These functions print what the columns mean:

.. code-block:: python

   stim.describe()                    # all columns
   stim.describe("duplicate_type")    # one column

   # all values of one image, with their meaning
   stim.images.describe("shared_12rep_THINGS+_kmeans_151_apple.jpg")

The same table defines the image names accepted by the image accessor:

.. code-block:: python

   name = metadata.loc[0, "image_name"]
   image = stim.images.get(name)

Subject-Level Joins
-------------------

For analyses aligned to fMRI trials, use
:attr:`laion_fmri.Subject.metadata` rather than joining events files by
hand. It concatenates the per-session trial tables and adds the
metadata-derived columns ``image_name``, ``stim_idx``,
``unique_or_shared``, and ``dataset``. The row index is the global trial
index used by ``sub.images`` and the derived stimulus accessors
documented in :doc:`stimulus_derivatives`.

.. code-block:: python

   sub = laion_fmri.load_subject("sub-01")

   trials = sub.metadata
   trials[[
       "session", "session_trial", "image_name",
       "stim_idx", "unique_or_shared", "dataset",
   ]].head()

   trial = 42
   image_name = trials.loc[trial, "image_name"]

   img = sub.images.get(trial)

For beta-to-stimulus alignment details, see :doc:`glmsingle_betas`.

.. _duplicates-and-repetitions:

Duplicates and Repetitions
==========================

Every image has its own file name, but a few images show the same photo. Except
for some OOD images, which were made from other images on purpose, this was not
fully intentional. The unique images of the participants were not chosen at
random, but to show similar content: for example, each participant saw a
different photo of a church. In a few rare cases, it was the same photo of the
same church, most often cropped differently. This was hard to notice, because
different photos can also look almost the same, like two tourist photos of the
Eiffel Tower.

For a completely duplicate-free image set, for example to train a model on
all images, 284 of the 25,052 images (1.1%) have to be left out. Only 18 of
them are exact duplicates, meaning the same photo twice. Most are different
crops of the same photo: 111 minor crops, which show almost the same part of
it, and 65 major crops, which show a clearly different part. In 7 images, an
object in the photo was changed. The remaining 83 come from versions made on
purpose: 59 cropped and 24 gaudy images of the OOD image set were made from 79
THINGSplus photos. Of these, 64 photos, 12 cropped and 7 gaudy images have to
be left out.

To train a model on the data of only one participant, fewer images have to be
left out: between 39 and 50 of the 6,204 images this participant saw,
depending on the participant. The other duplicates were seen only by another
participant, so they are not in this participant's data.

Leaving out duplicates
----------------------

By default, all images stay in. To leave out duplicates, make two choices:
which duplicates count, and whether they count for each participant or for
the whole dataset. One image of each photo stays in, chosen in this order:
images with 12 repetitions first, then cropped OOD images, gaudy OOD images,
other shared images, and unique images.

**1. Which duplicates?**

Example: the THINGSplus photo ``hot-air_balloon.jpg``, which is there in
three different versions.

.. list-table::
   :header-rows: 1
   :widths: 25 25 25 25
   :width: 100%

   * -
     - THINGSplus photo
     - Gaudy (OOD)
     - Cropped (OOD)
   * -
     - .. image:: _static/duplicates/balloon_photo.jpg
          :width: 150px
          :alt: Photo of a hot-air balloon with background
     - .. image:: _static/duplicates/balloon_gaudy.jpg
          :width: 150px
          :alt: Gaudy version of the same photo
     - .. image:: _static/duplicates/balloon_cropped.png
          :width: 150px
          :alt: Cropped version of the same photo without background
   * - ``"model"``
     - left out
     - left out
     - stays in
   * - ``"human"``
     - stays in
     - stays in
     - stays in

* With ``drop_duplicates="model"``, all duplicates are left out, regardless of
  the type of duplication. This includes versions made on purpose, like the
  gaudy balloon. Only one image of each group of duplicates stays in, here
  the cropped balloon without background. For models this matters much more than for
  humans: they work with the exact pixel values, and versions of one photo
  share many of them. If one version is in the training data and another in
  the test data, the model has already seen part of the test image, and its
  result looks better than it is.
* With ``drop_duplicates="human"``, only duplicates that look the same or
  almost the same are left out. These are the exact duplicates (the same photo
  twice) and the minor crops (almost the same part of the photo).
  All three balloons stay in: humans do not compare exact pixel values, and
  to them these images look different enough in semantic content. When the
  content changes dramatically, it is sometimes not even possible for a human
  to judge whether two images come from the same photo.

**2. Seen by whom?**

Example: a simple shape image of the OOD image set. The crops were made here
only to show what duplicates look like, the image has no actual duplicate.

.. list-table::
   :header-rows: 1
   :widths: 25 25 25 25
   :width: 100%

   * -
     - Full image
     - Minor crop
     - Major crop
   * -
     - .. image:: _static/duplicates/shape_full.jpg
          :width: 150px
          :alt: Shape image
     - .. image:: _static/duplicates/shape_minor.jpg
          :width: 150px
          :alt: Almost the same part of the shape image
     - .. image:: _static/duplicates/shape_major.jpg
          :width: 150px
          :alt: A clearly different part of the shape image
   * - seen by
     - ``sub-01``
     - ``sub-01``
     - ``sub-06``
   * - ``"participant"``
     - stays in
     - left out
     - stays in
   * - ``"dataset"``
     - stays in
     - left out
     - left out

* With ``level="participant"``, a duplicate is left out only if the same
  participant saw both images.
  ``sub-01`` saw the full image and the minor crop, so the minor crop is
  left out. Only ``sub-06`` saw the major crop, so it stays in. Use this if
  you analyze each participant separately, for example with one model per
  participant. A model trained and tested only on the data of ``sub-06``
  never gets the full image, so leaving out the major crop would only lose
  data.
* With ``level="dataset"``, a duplicate is left out no matter which
  participant saw it, so both crops are left out.
  Use this if you combine participants, for example to train one model on
  the data of all of them. Otherwise it could be trained on the full image
  seen by ``sub-01`` and tested on the major crop seen by ``sub-06``.

This is the result with ``drop_duplicates="model"``. With ``"human"``, the
major crop stays in, because it usually looks different enough in its
semantic content.

.. code-block:: python

   import laion_fmri

   stim = laion_fmri.load_stimuli()
   images = stim.images.select(drop_duplicates="model", level="dataset")

This is the strictest choice: every photo is there only once, and 24,768
images stay in.

Number of images left out by each choice:

.. list-table::
   :header-rows: 1

   * -
     - ``level="participant"``
     - ``level="dataset"``
   * - ``drop_duplicates="model"``
     - | **152 in total** (0.6%)
       | 39 to 50 per participant
     - | **284 in total** (1.1%)
   * - ``drop_duplicates="human"``
     - | **50 in total** (0.2%)
       | 6 to 13 per participant
     - | **130 in total** (0.5%)

"In total" means all five participants together, out of all 25,052 images. An
image that several participants saw counts only once in the total.

Leaving out images with missing repetitions
-------------------------------------------

Every image was planned to be shown 4 or 12 times to a participant. For 40
images, one participant missed one repetition: 25 images were shown only 3
instead of 4 times, and 15 images only 11 instead of 12 times. That is 8
images per participant. To leave them out, choose a ``subject`` and one of
these:

* ``min_reps=4`` leaves out only the images shown 3 times. The images
  shown 11 times stay in.
* ``complete_reps=True`` leaves out both, the images shown 3 times and the
  images shown 11 times.

Combining choices
-----------------

All choices can be combined. Example: all images planned for 4
repetitions that ``sub-01`` really saw 4 times, without duplicates:

.. code-block:: python

   images = stim.images.select(
       subject="sub-01",
       n_reps="4rep",
       complete_reps=True,
       drop_duplicates="model",
       level="participant",
   )

The same choices work for trials. Duplicates are looked for in all sessions of
the participant, so an image that is left out in one session is left out in all
others too.

The THINGSplus photo ``apple.jpg`` shows how the choices work together.
``sub-01`` saw two versions of it: the photo with background 12 times and the
cropped version (OOD) 4 times.

**Example A: use only one group of repetitions**

Make all choices in one step. With ``n_reps="12rep"``, the apple with background
stays in. With ``n_reps="4rep"``, only the cropped apple is selected, so it
stays in instead.

.. code-block:: python

   sub = laion_fmri.load_subject("sub-01")
   betas = sub.get_betas("ses-01")
   keep = sub.images.trial_mask(
       "ses-01",
       n_reps="12rep",
       complete_reps=True,
       drop_duplicates="model",
       level="participant",
   )
   betas_a = betas[keep]

**Example B: use both groups of repetitions**

Use this, for example, to train a model on the images with 4 repetitions and
test it on those with 12. First leave out the duplicates among all images of the
participant, and only then select the repetitions. The apple with background
stays in and the cropped one is left out, so no photo is in both groups.

.. code-block:: python

   no_duplicates = sub.images.trial_mask(
       "ses-01", drop_duplicates="model", level="participant",
   )
   shown_4_times = sub.images.trial_mask(
       "ses-01", n_reps="4rep", complete_reps=True,
   )
   shown_12_times = sub.images.trial_mask(
       "ses-01", n_reps="12rep", complete_reps=True,
   )
   betas_b_4 = betas[no_duplicates & shown_4_times]
   betas_b_12 = betas[no_duplicates & shown_12_times]

This is what happens to the two apples, and how many images of ``sub-01`` stay
in over all sessions:

.. list-table::
   :header-rows: 1
   :widths: 25 29 29 17
   :width: 100%

   * -
     - | Apple with background,
       | 12 repetitions
     - | Cropped apple,
       | 4 repetitions
     - Images
   * - All images
     - stays in
     - stays in
     - 6,204
   * - A with ``"12rep"``
     - **stays in**
     - not selected
     - 878
   * - A with ``"4rep"``
     - not selected
     - **stays in**
     - 5,295
   * - B, both groups
     - **stays in**
     - left out
     - 5,270 + 878

``stim.images.select_help()`` prints an explanation of all choices.

Please note that duplicates are left out last, so no photo gets lost. That is
why the cropped apple stays in when you select only the images with 4
repetitions. Only ``subject`` works differently: with
``level="dataset"``, duplicates seen by other participants still count.
Example: for ``sub-06`` the major crop from above is left out, because
``sub-01`` saw the full image.

Distribution of Stimuli
=======================

To visualise where the different source pools sit relative to one
another in image-feature space, every stimulus was projected to two
dimensions with t-SNE applied to its OpenCLIP ViT-H/14 embedding
(perplexity 30, PCA-50 initialisation).

.. figure:: _static/stimuli_distribution.png
   :align: center
   :width: 75%
   :alt: t-SNE projection of all 25,052 stimuli in CLIP feature space, coloured by source pool

   t-SNE projection of the 25,052 LAION-fMRI stimuli in CLIP feature
   space, coloured by source pool. The plot is reproducible from
   ``docs/scripts/make_stimuli_tsne.py``.

Loading the Stimulus Set
========================

The :mod:`laion_fmri` package separates downloading from loading:

.. code-block:: python

   import laion_fmri

   # Raw stimulus images + task-images_metadata.csv.
   # See Data Access for raw-image access requirements.
   laion_fmri.download_stimuli()
   stim = laion_fmri.load_stimuli()

   stim.metadata.head()                       # task-images_metadata.csv
   image = stim.images.get(
       "shared_12rep_LAION_cluster_1003_i0.jpg",
   )                                          # PIL.Image

Subject-level accessors provide trial-aligned views. Use
``Subject.metadata`` for a concatenated trial table with derived
``image_name``, ``stim_idx``, ``unique_or_shared``, and ``dataset``
columns. The row index of that table is the global trial index accepted
by ``sub.images``.

.. code-block:: python

   import laion_fmri

   sub = laion_fmri.load_subject("sub-01")

   trials = sub.metadata
   trial = 42  # global row index in sub.metadata

   img = sub.images.get(trial)                # PIL.Image
   raw = sub.images[trial]                    # raw encoded image bytes
   session_imgs = sub.images.array("ses-01")  # (n, 1000, 1000, 3) uint8

See :doc:`stimulus_derivatives` for pretrained embeddings, object
segmentations, captions, and their subject-level accessors, and
:doc:`stimulus_labels` for the labels of every image and the trial masks
of ``sub.labels``. See also
:doc:`train_test_splits` for how stimuli are partitioned into training
and test sets.
