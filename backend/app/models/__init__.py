"""Import all models so Base.metadata is fully populated (Alembic autogenerate, tests)."""

from app.models import lifecycle  # noqa: F401 — registers the before_flush anchor listener
from app.models.acquisition_click import AcquisitionClick, AcquisitionDaily
from app.models.admin_account import AdminAccount
from app.models.admin_audit_log import AdminAuditLog
from app.models.admin_invite import AdminInvite
from app.models.admin_passkey import AdminPasskey
from app.models.analytics_event import AnalyticsEvent
from app.models.base import Base
from app.models.category import Category
from app.models.chat_message import ChatMessage
from app.models.deal import Deal
from app.models.device_token import DeviceToken
from app.models.enums import (
    BgStatus,
    DealStatus,
    EventStatus,
    FeedbackKind,
    FeedbackPlatform,
    FeedbackStatus,
    InteractionOutcome,
    ItemCondition,
    ItemStatus,
    ItemType,
    LookSlot,
    OpsNotifyTargetKind,
    PaymentStatus,
    PickupItemsEstimate,
    PickupRequestStatus,
    PointsTxType,
    ReferralClaimStatus,
    ReferralStatus,
    ShopCategoryMapStatus,
    ShopInteractionOutcome,
    ShopNetwork,
    ShopPlacement,
    ShopProductStatus,
    TasteLane,
    TasteSeason,
    TelegramLinkState,
    TryonCreditType,
    UserReportReason,
    UserReportResolution,
    WardrobeDisplayMode,
    WardrobeSourceType,
)
from app.models.event import Event, EventSeen
from app.models.favorite import Favorite
from app.models.feedback import Feedback
from app.models.feedback_reply import FeedbackReply
from app.models.item import Item
from app.models.item_features import ItemFeatures
from app.models.item_interaction import ItemInteraction
from app.models.look import Look
from app.models.look_item import LookItem
from app.models.new_accent import (
    AccessPeriod,
    FeedDailyStat,
    FreeGrant,
    MoodBuild,
    MoodReport,
    RenderCache,
    ShopView,
    StyleProfile,
    StylistMemory,
    StylistMessage,
    StylistReport,
    Subscription,
    SubscriptionPayment,
)
from app.models.ops_notify_target import OpsNotifyTarget
from app.models.payment import Payment
from app.models.pickup_request import PickupRequest
from app.models.points_transaction import PointsTransaction
from app.models.promo_campaign import PromoCampaign, PromoCampaignRedemption
from app.models.promo_code import PromoCode
from app.models.referral import Referral, ReferralLink, ReferralPhoneClaim
from app.models.shop import (
    ShopCategoryMap,
    ShopFavorite,
    ShopFrameBatch,
    ShopOutClick,
    ShopProduct,
    ShopSku,
    ShopStore,
    ShopSwipeLeft,
)
from app.models.shop_interaction import ShopInteraction
from app.models.shop_out_intent import ShopOutIntent
from app.models.shop_product_features import ShopAttrCache, ShopProductFeatures
from app.models.swipe_left import SwipeLeft
from app.models.telegram_link import TelegramLink, TgBonusChat
from app.models.tryon_credit import TryonCredit
from app.models.tryon_result import TryOnResult
from app.models.user import User
from app.models.user_block import UserBlock
from app.models.user_category_taste import UserCategoryTaste
from app.models.user_consent import UserConsent
from app.models.user_feature_taste import UserFeatureTaste
from app.models.user_report import UserReport
from app.models.user_store_taste import UserStoreTaste
from app.models.wardrobe_custom_category import WardrobeCustomCategory  # noqa: F401 — metadata
from app.models.wardrobe_drawer_pref import WardrobeDrawerPref  # noqa: F401 — metadata
from app.models.wardrobe_item import WardrobeItem

# isort: split
# D-138 (draft): раздел «Деньги» в CRM — таблицы ввода + журналы расхода/квот. Блок append-only
# (07-decisions: этот файл делят два агента), поэтому сортируется отдельно от основного списка.
from app.models.acquisition_spend import AcquisitionSpend
from app.models.feature_quota_hit import FeatureQuotaHit
from app.models.feature_usage import FeatureUsage
from app.models.fixed_cost import FixedCost
from app.models.founder_hours_log import FounderHoursLog
from app.models.money_setting import MoneySetting

# isort: split
# D-175/D-176: автопостинг в Telegram-канал.
from app.models.autopost import (
    AutopostCreativeTemplate,
    AutopostPost,
    AutopostTextTemplate,
    PostLook,
)

# isort: split
# §17 tg-autopost, D-181: мода в образе дня.
from app.models.fashion import (
    FashionGuide,
    FashionPhrase,
    FashionSignalPoint,
    FashionSourceRun,
    FashionTrend,
    FashionTrendOverride,
)

# isort: split
# D-182: анкета «Твой мудборд» с лендинга.
from app.models.moodboard import MoodboardApplication

__all__ = [
    "AcquisitionClick",
    "AcquisitionDaily",
    "AdminAccount",
    "AdminAuditLog",
    "AdminInvite",
    "AdminPasskey",
    "AnalyticsEvent",
    "Base",
    "BgStatus",
    "Category",
    "ChatMessage",
    "Deal",
    "DealStatus",
    "DeviceToken",
    "Event",
    "EventSeen",
    "EventStatus",
    "Favorite",
    "Feedback",
    "FeedbackKind",
    "FeedbackPlatform",
    "FeedbackReply",
    "FeedbackStatus",
    "InteractionOutcome",
    "Item",
    "ItemCondition",
    "ItemFeatures",
    "ItemInteraction",
    "ItemStatus",
    "ItemType",
    "Look",
    "LookItem",
    "OpsNotifyTarget",
    "OpsNotifyTargetKind",
    "LookSlot",
    "Payment",
    "PaymentStatus",
    "PickupItemsEstimate",
    "PickupRequest",
    "PickupRequestStatus",
    "PointsTransaction",
    "PointsTxType",
    "PromoCampaign",
    "PromoCampaignRedemption",
    "PromoCode",
    "Referral",
    "ReferralClaimStatus",
    "ReferralLink",
    "ReferralPhoneClaim",
    "ReferralStatus",
    "ShopCategoryMap",
    "ShopCategoryMapStatus",
    "ShopFrameBatch",
    "ShopFavorite",
    "ShopNetwork",
    "ShopAttrCache",
    "ShopInteraction",
    "ShopInteractionOutcome",
    "ShopOutClick",
    "ShopOutIntent",
    "ShopPlacement",
    "ShopProduct",
    "ShopProductFeatures",
    "ShopProductStatus",
    "ShopSku",
    "ShopStore",
    "ShopSwipeLeft",
    "SwipeLeft",
    "TasteLane",
    "TasteSeason",
    "TelegramLink",
    "TelegramLinkState",
    "TgBonusChat",
    "TryOnResult",
    "TryonCredit",
    "TryonCreditType",
    "User",
    "UserBlock",
    "UserCategoryTaste",
    "UserFeatureTaste",
    "UserConsent",
    "UserReport",
    "UserReportReason",
    "UserReportResolution",
    "UserStoreTaste",
    "WardrobeDisplayMode",
    "WardrobeItem",
    "WardrobeSourceType",
    # D-138 (draft)
    "AcquisitionSpend",
    "FeatureQuotaHit",
    "FeatureUsage",
    "FixedCost",
    "FounderHoursLog",
    "MoneySetting",
    # D-175/D-176
    "AutopostCreativeTemplate",
    "AutopostPost",
    "AutopostTextTemplate",
    "PostLook",
    # D-181
    "FashionGuide",
    "FashionPhrase",
    "FashionSignalPoint",
    "FashionSourceRun",
    "FashionTrend",
    "FashionTrendOverride",
    # D-182
    "MoodboardApplication",
    "FeedDailyStat",
    "FreeGrant",
    "RenderCache",
    "ShopView",
    "StyleProfile",
    "StylistMemory",
    "StylistMessage",
    "StylistReport",
    "MoodBuild",
    "MoodReport",
    "Subscription",
    "SubscriptionPayment",
    "AccessPeriod",
]
