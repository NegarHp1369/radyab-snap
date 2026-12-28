"""Only reviewed columns are selectable. New model fields stay private by default."""

import logging

from sqladmin import Admin, ModelView
from sqladmin.filters import BooleanFilter, StaticValuesFilter
from sqlalchemy import Select
from sqlalchemy.orm import load_only
from starlette.exceptions import HTTPException
from starlette.requests import Request
from wtforms.validators import DataRequired, Length

from app.models import (
    AIRequest,
    Case,
    CaseEvent,
    ChatSummary,
    DriverReport,
    InternalNote,
    Item,
    Message,
    Reservation,
    Trip,
    User,
    Vehicle,
)

logger = logging.getLogger(__name__)


class EnumFilter(StaticValuesFilter):
    def __init__(self, column):
        super().__init__(column, [(v, v) for v in column.type.enums])

    async def get_filtered_query(self, query, value, model):
        if value not in {"__all", "", *(v for v, _ in self.values)}:
            raise HTTPException(400, "Invalid filter")
        return await super().get_filtered_query(query, value, model)


class TeamView(ModelView):
    can_create = can_delete = can_edit = can_export = can_import = False
    page_size = 25
    page_size_options = [10, 25, 50]

    def __init__(self):
        self.column_sortable_list = self.column_list
        self.column_default_sort = (self.pk_columns[0].key, True)
        super().__init__()

    def get_details_columns(self) -> list[str]:
        # SQLAdmin otherwise exposes every column on the details page.
        return self.get_list_columns()

    def list_query(self, request: Request) -> Select:
        return super().list_query(request).options(load_only(*self.column_list, raiseload=True))

    def details_query(self, request: Request) -> Select:
        return super().details_query(request).options(load_only(*self.column_list, raiseload=True))


def register_views(admin: Admin) -> None:
    # SQLAdmin attaches session factories to view classes. Keep them local to this app.
    class Cases(TeamView, model=Case):
        name_plural = "Cases"
        column_list = [
            Case.id,
            Case.tracking_code,
            Case.trip_id,
            Case.operator_id,
            Case.kind,
            Case.status,
            Case.created_at,
            Case.closed_at,
        ]
        column_searchable_list = [Case.tracking_code]
        column_filters = [EnumFilter(Case.status), EnumFilter(Case.kind)]

    class Events(TeamView, model=CaseEvent):
        column_list = [
            CaseEvent.id,
            CaseEvent.case_id,
            CaseEvent.kind,
            CaseEvent.actor_id,
            CaseEvent.new_operator_id,
            CaseEvent.reservation_id,
            CaseEvent.occurred_at,
        ]
        column_filters = [EnumFilter(CaseEvent.kind)]

    class Items(TeamView, model=Item):
        column_list = [
            Item.id,
            Item.merged_into_id,
            Item.merged_by,
            Item.merged_at,
            Item.version,
            Item.created_at,
        ]

    class Reservations(TeamView, model=Reservation):
        column_list = [
            Reservation.id,
            Reservation.item_id,
            Reservation.case_id,
            Reservation.status,
            Reservation.reserved_by,
            Reservation.reserved_at,
            Reservation.ended_by,
            Reservation.ended_at,
        ]
        column_filters = [EnumFilter(Reservation.status)]

    class Reports(TeamView, model=DriverReport):
        column_list = [
            DriverReport.id,
            DriverReport.tracking_code,
            DriverReport.item_id,
            DriverReport.vehicle_id,
            DriverReport.kind,
            DriverReport.recorded_by,
            DriverReport.found_at,
            DriverReport.created_at,
        ]
        column_searchable_list = [DriverReport.tracking_code]
        column_filters = [EnumFilter(DriverReport.kind)]

    class Users(TeamView, model=User):
        column_list = [User.id, User.username, User.display_name, User.role, User.is_active]
        column_searchable_list = [User.username, User.display_name]
        column_filters = [EnumFilter(User.role), BooleanFilter(User.is_active)]

    class Trips(TeamView, model=Trip):
        column_list = [Trip.id, Trip.passenger_id, Trip.vehicle_id, Trip.ended_at]

    class Vehicles(TeamView, model=Vehicle):
        column_list = [Vehicle.id, Vehicle.model, Vehicle.color]
        column_searchable_list = [Vehicle.model, Vehicle.color]
        can_edit = True
        form_columns = [Vehicle.model, Vehicle.color]
        form_args = {
            field: {"validators": [DataRequired(), Length(max=100)], "filters": [str.strip]}
            for field in ("model", "color")
        }

        async def update_model(self, request: Request, pk: str, data: dict) -> Vehicle:
            if set(data) != {"model", "color"}:
                raise HTTPException(400, "Unexpected vehicle fields")
            vehicle = await super().update_model(request, pk, data)
            logger.info(
                "Team account %r updated vehicle %s", request.session["user_id"], vehicle.id
            )
            return vehicle

    class Messages(TeamView, model=Message):
        column_list = [
            Message.id,
            Message.case_id,
            Message.seq_no,
            Message.sender,
            Message.status,
            Message.created_at,
            Message.finished_at,
        ]
        column_filters = [EnumFilter(Message.status), EnumFilter(Message.sender)]

    class Notes(TeamView, model=InternalNote):
        column_list = [
            InternalNote.id,
            InternalNote.case_id,
            InternalNote.author_id,
            InternalNote.created_at,
        ]

    class Requests(TeamView, model=AIRequest):
        name_plural = "AI Requests"
        column_list = [
            AIRequest.id,
            AIRequest.case_id,
            AIRequest.purpose,
            AIRequest.status,
            AIRequest.attempt_no,
            AIRequest.model_name,
            AIRequest.input_tokens,
            AIRequest.output_tokens,
            AIRequest.enqueued_at,
            AIRequest.finished_at,
        ]
        column_filters = [EnumFilter(AIRequest.status), EnumFilter(AIRequest.purpose)]

    class Summaries(TeamView, model=ChatSummary):
        name_plural = "Chat Summaries"
        column_list = [
            ChatSummary.ai_request_id,
            ChatSummary.status,
            ChatSummary.revision,
            ChatSummary.reviewed_by,
            ChatSummary.reviewed_at,
            ChatSummary.created_at,
        ]
        column_filters = [EnumFilter(ChatSummary.status)]

    for view in (
        Cases,
        Events,
        Items,
        Reservations,
        Reports,
        Users,
        Trips,
        Vehicles,
        Messages,
        Notes,
        Requests,
        Summaries,
    ):
        admin.add_view(view)
