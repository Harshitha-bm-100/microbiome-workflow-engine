from unittest.mock import Mock, patch

from django.test import TestCase
from django.urls import reverse

from .models import Experiment, Run, Sample, Study
from .services import MetadataNotFound, get_or_fetch_study

STUDY_ACCESSION = "PRJNA123456"

FILEREPORT = "\n".join([
    "\t".join([
        "study_accession",
        "sample_accession",
        "sample_alias",
        "sample_title",
        "sample_description",
        "scientific_name",
        "tax_id",
        "collection_date",
        "country",
        "lat",
        "lon",
        "experiment_accession",
        "experiment_title",
        "library_strategy",
        "library_layout",
        "instrument_platform",
        "instrument_model",
        "run_accession",
        "read_count",
        "base_count",
    ]),
    "\t".join([
        STUDY_ACCESSION,
        "SAMN00000001",
        "alias-1",
        "Sample one",
        "A gut sample",
        "Homo sapiens",
        "9606",
        "2020-01-02",
        "USA",
        "42.1",
        "-71.1",
        "SRX0000001",
        "Experiment one",
        "WGS",
        "PAIRED",
        "ILLUMINA",
        "Illumina HiSeq 2000",
        "SRR0000001",
        "100",
        "10000",
    ]),
    "\t".join([
        STUDY_ACCESSION,
        "SAMN00000001",
        "alias-1",
        "Sample one",
        "A gut sample",
        "Homo sapiens",
        "9606",
        "2020-01-02",
        "USA",
        "42.1",
        "-71.1",
        "SRX0000001",
        "Experiment one",
        "WGS",
        "PAIRED",
        "ILLUMINA",
        "Illumina HiSeq 2000",
        "SRR0000002",
        "50",
        "5000",
    ]),
]) + "\n"


def ena_response(text):
    response = Mock()
    response.text = text
    response.raise_for_status.return_value = None
    return response


class SaveMetadataTests(TestCase):
    @patch("metadata.services.requests.get")
    def test_first_search_saves_ena_rows(self, mock_get):
        mock_get.return_value = ena_response(FILEREPORT)

        study, from_database = get_or_fetch_study(STUDY_ACCESSION)

        self.assertFalse(from_database)
        self.assertEqual(study.status, Study.Status.COMPLETED)
        self.assertEqual(Sample.objects.count(), 1)
        self.assertEqual(Experiment.objects.count(), 1)
        self.assertEqual(Run.objects.count(), 2)

        sample = Sample.objects.get(sample_accession="SAMN00000001")
        self.assertEqual(sample.scientific_name, "Homo sapiens")
        self.assertEqual(sample.taxon_id, 9606)
        self.assertEqual(sample.lat_lon, "42.1, -71.1")

        experiment = Experiment.objects.get(experiment_accession="SRX0000001")
        self.assertEqual(experiment.study, study)
        self.assertEqual(experiment.sample, sample)
        self.assertEqual(experiment.layout, "PAIRED")
        self.assertEqual(experiment.instrument, "Illumina HiSeq 2000")

        run = Run.objects.get(run_accession="SRR0000001")
        self.assertEqual(run.read_count, 100)
        self.assertEqual(run.base_count, 10000)
        self.assertEqual(run.raw_metadata["run_accession"], "SRR0000001")

    @patch("metadata.services.requests.get")
    def test_second_search_reuses_the_database(self, mock_get):
        mock_get.return_value = ena_response(FILEREPORT)

        first, first_from_database = get_or_fetch_study(STUDY_ACCESSION)
        second, second_from_database = get_or_fetch_study(STUDY_ACCESSION)

        self.assertFalse(first_from_database)
        self.assertTrue(second_from_database)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(Run.objects.count(), 2)
        mock_get.assert_called_once()

    @patch("metadata.services.requests.get")
    def test_unknown_accession_is_not_saved(self, mock_get):
        mock_get.return_value = ena_response("run_accession\tstudy_accession\n")

        with self.assertRaises(MetadataNotFound):
            get_or_fetch_study(STUDY_ACCESSION)

        self.assertEqual(Study.objects.count(), 0)


class SearchViewTests(TestCase):
    @patch("metadata.services.requests.get")
    def test_repeat_search_says_the_data_came_from_the_database(self, mock_get):
        mock_get.return_value = ena_response(FILEREPORT)
        url = reverse("metadata_search")

        first = self.client.post(url, {"study_accession": STUDY_ACCESSION})
        second = self.client.post(url, {"study_accession": STUDY_ACCESSION})

        self.assertContains(first, "Fetched from ENA and saved.")
        self.assertContains(first, "SRR0000001")
        self.assertContains(second, "Loaded from the database. ENA was not called.")
        self.assertContains(second, "SRR0000002")
        mock_get.assert_called_once()
