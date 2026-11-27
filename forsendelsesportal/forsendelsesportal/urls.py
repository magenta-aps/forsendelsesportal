# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0
from typing import List

from django.urls import URLPattern, URLResolver, path

from forsendelsesportal.views import (
    DocumentBatchApprovalView,
    DocumentBatchCreateView,
    DocumentBatchDetailView,
    DocumentBatchEboksSendView,
    DocumentBatchEboksTitleView,
    DocumentBatchIdMapView,
    DocumentBatchListView,
    DocumentBatchSubmitForApprovalView,
    DocumentCreateSingleView,
    DocumentDownloadView,
    DocumentListView,
    DocumentSendView,
    DocumentView,
    EboksMessageListView,
    RootView,
    TemplateCreateView,
    TemplateDetailView,
    TemplateDownloadView,
    TemplateGuideView,
    TemplateListView,
    TemplateRenderFormView,
    TemplateRenderOutputView,
    TemplateRenderPresetView,
)

app_name = "forsendelsesportal"

urlpatterns: List[URLResolver | URLPattern] = [
    path("", RootView.as_view(), name="root"),
    path("template", TemplateListView.as_view(), name="template_list"),
    path("template/create", TemplateCreateView.as_view(), name="template_create"),
    path("template/<int:pk>", TemplateDetailView.as_view(), name="template_detail"),
    path(
        "template/<int:pk>/download",
        TemplateDownloadView.as_view(),
        name="template_download",
    ),
    path(
        "template/<int:pk>/render_form",
        TemplateRenderFormView.as_view(),
        name="template_render_form",
    ),
    path(
        "template/<int:pk>/render",
        TemplateRenderOutputView.as_view(),
        name="template_render",
    ),
    path(
        "template/<int:pk>/preset",
        TemplateRenderPresetView.as_view(),
        name="template_preset",
    ),
    path(
        "template/guide",
        TemplateGuideView.as_view(),
        name="template_guide",
    ),
    path(
        "documentbatch",
        DocumentBatchListView.as_view(),
        name="batch_list",
    ),
    path(
        "documentbatch/create",
        DocumentBatchCreateView.as_view(),
        name="batch_create",
    ),
    path(
        "documentbatch/<int:pk>",
        DocumentBatchDetailView.as_view(),
        name="batch_view",
    ),
    path(
        "documentbatch/<int:pk>/id_map",
        DocumentBatchIdMapView.as_view(),
        name="batch_id_map",
    ),
    path(
        "documentbatch/<int:pk>/eboks",
        DocumentBatchEboksSendView.as_view(),
        name="batch_eboks",
    ),
    path(
        "documentbatch/<int:pk>/submit",
        DocumentBatchSubmitForApprovalView.as_view(),
        name="batch_submit_for_approval",
    ),
    path(
        "documentbatch/<int:pk>/approve",
        DocumentBatchApprovalView.as_view(),
        name="batch_approve",
    ),
    path(
        "documentbatch/<int:pk>/title",
        DocumentBatchEboksTitleView.as_view(),
        name="batch_title",
    ),
    path(
        "document/<int:pk>",
        DocumentView.as_view(),
        name="document_view",
    ),
    path(
        "document/create",
        DocumentCreateSingleView.as_view(),
        name="batch_create_single",
    ),
    path(
        "document",
        DocumentListView.as_view(),
        name="document_list",
    ),
    path(
        "document/<int:pk>/download",
        DocumentDownloadView.as_view(),
        name="document_download",
    ),
    path(
        "document/<int:document_pk>/eboks_messages",
        EboksMessageListView.as_view(),
        name="document_eboks_messages",
    ),
    path("document/<int:pk>/send", DocumentSendView.as_view(), name="document_send"),
]
