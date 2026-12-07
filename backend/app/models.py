from sqlalchemy import Column, Integer, String, Text, Float, Boolean, DateTime, Date, ForeignKey, Enum as SAEnum, Table, Uuid
from sqlalchemy.orm import relationship
from datetime import datetime, UTC
import enum

# Корректное определение utcnow

def utcnow() -> datetime:
    # PostgreSQL columns are TIMESTAMP WITHOUT TIME ZONE in current migrations.
    return datetime.now(UTC).replace(tzinfo=None)

from app.database import Base

# --- New models for editable directories ---
class RecipeCategory(Base):
    __tablename__ = "recipe_categories"
    id = Column(Integer, primary_key=True)
    name = Column(String(100), unique=True, nullable=False)
    is_deleted = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=utcnow)


class CookingMethodDirectory(Base):
    __tablename__ = "cooking_methods"
    id = Column(Integer, primary_key=True)
    name = Column(String(100), unique=True, nullable=False)
    emoji = Column(String(10), nullable=True)
    is_deleted = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=utcnow)

# Association table for many-to-many Recipe <-> RecipeCategory
from sqlalchemy import UniqueConstraint
recipe_categories_association = Table(
    "recipe_categories_association",
    Base.metadata,
    Column("recipe_id", Integer, ForeignKey("recipes.id", ondelete="CASCADE"), primary_key=True),
    Column("category_id", Integer, ForeignKey("recipe_categories.id", ondelete="CASCADE"), primary_key=True),
    UniqueConstraint("recipe_id", "category_id", name="uq_recipe_category"),
)


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    username = Column(String(50), unique=True, nullable=False)
    hashed_password = Column(String(200), nullable=False)
    created_at = Column(DateTime, default=utcnow)


class MiveraltaMemberMapping(Base):
    __tablename__ = "miveralta_member_mappings"
    id = Column(Integer, primary_key=True)
    family_id = Column(Uuid(as_uuid=False), nullable=False)
    member_id = Column(Uuid(as_uuid=False), nullable=False)
    kitchen_user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    __table_args__ = (
        UniqueConstraint("family_id", "member_id", name="uq_miveralta_family_member"),
        UniqueConstraint("kitchen_user_id", name="uq_miveralta_kitchen_user"),
    )


class MiveraltaIdempotencyRecord(Base):
    __tablename__ = "miveralta_idempotency_records"
    id = Column(Integer, primary_key=True)
    family_id = Column(Uuid(as_uuid=False), nullable=False)
    member_id = Column(Uuid(as_uuid=False), nullable=False)
    idempotency_key = Column(Uuid(as_uuid=False), nullable=False)
    request_hash = Column(String(64), nullable=False)
    recipe_id = Column(Integer, nullable=False)
    response_json = Column(Text, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    __table_args__ = (
        UniqueConstraint("family_id", "member_id", "idempotency_key", name="uq_miveralta_idempotency"),
    )


class Recipe(Base):
    __tablename__ = "recipes"
    id = Column(Integer, primary_key=True)
    title = Column(String(200), nullable=False)
    categories = relationship(
        "RecipeCategory",
        secondary=recipe_categories_association,
        backref="recipes",
        lazy="selectin",
    )
    ingredients = Column(Text, nullable=False, default="")
    recipe = Column(Text, nullable=True)
    shopping_list = Column(Text, nullable=False, default="")
    cooking_method_id = Column(Integer, ForeignKey("cooking_methods.id"), nullable=True)
    cooking_method = relationship("CookingMethodDirectory", lazy="joined")
    servings = Column(Integer, nullable=False, default=4)
    cooking_time_minutes = Column(Integer, nullable=True)
    active_cooking_time_minutes = Column(Integer, nullable=True)
    freezer_friendly = Column(Boolean, nullable=False, default=False)
    is_dietary = Column(Boolean, nullable=False, default=False)
    additional_material_path = Column(String(500), nullable=True)
    additional_material_original_name = Column(String(255), nullable=True)
    extra_info = Column(Text, nullable=True)
    image_path = Column(String(500), nullable=True)
    family_id = Column(Uuid(as_uuid=False), nullable=True)
    owner_member_id = Column(Uuid(as_uuid=False), nullable=True)
    visibility = Column(String(20), nullable=True)
    version = Column(Integer, nullable=False, default=1, server_default="1")
    integration_description = Column(Text, nullable=True)
    integration_categories = Column(Text, nullable=True)
    source_url = Column(String(2_000), nullable=True)
    attribution = Column(Text, nullable=True)

    # KBJU per serving (auto-calculated)
    calories = Column(Float, nullable=True)
    proteins = Column(Float, nullable=True)
    fats = Column(Float, nullable=True)
    carbs = Column(Float, nullable=True)
    kbju_calculated = Column(Boolean, default=False)

    created_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)

    menu_items = relationship("MenuItem", back_populates="recipe")


class MenuStatus(str, enum.Enum):
    active = "active"
    closed = "closed"


class Menu(Base):
    __tablename__ = "menus"
    id = Column(Integer, primary_key=True)
    title = Column(String(200), nullable=False)
    weeks = Column(Integer, nullable=False, default=1)
    status = Column(SAEnum(MenuStatus), nullable=False, default=MenuStatus.active)
    created_at = Column(DateTime, default=utcnow)
    closed_at = Column(DateTime, nullable=True)

    items = relationship("MenuItem", back_populates="menu", order_by="MenuItem.position", cascade="all, delete-orphan")


class MenuItem(Base):
    __tablename__ = "menu_items"
    id = Column(Integer, primary_key=True)
    menu_id = Column(Integer, ForeignKey("menus.id", ondelete="CASCADE"), nullable=False)
    recipe_id = Column(Integer, ForeignKey("recipes.id", ondelete="CASCADE"), nullable=True)  # None = per-member only
    position = Column(Integer, nullable=False, default=0)
    week_number = Column(Integer, nullable=False, default=1)
    day_of_week = Column(Integer, nullable=True)  # 1-7, optional
    meal_type = Column(String(50), nullable=True)  # breakfast/lunch/dinner
    is_cooked = Column(Boolean, default=False)
    note = Column(String(500), nullable=True)

    menu = relationship("Menu", back_populates="items")
    recipe = relationship("Recipe", back_populates="menu_items", foreign_keys=[recipe_id])
    member_assignments = relationship(
        "MenuItemMember", back_populates="menu_item", cascade="all, delete-orphan"
    )


class MenuItemMember(Base):
    """Per-member recipe assignment within a menu slot (day + meal_type)."""
    __tablename__ = "menu_item_members"
    id = Column(Integer, primary_key=True)
    menu_item_id = Column(Integer, ForeignKey("menu_items.id", ondelete="CASCADE"), nullable=False)
    member_id = Column(Integer, ForeignKey("family_members.id", ondelete="CASCADE"), nullable=False)
    recipe_id = Column(Integer, ForeignKey("recipes.id", ondelete="CASCADE"), nullable=False)

    menu_item = relationship("MenuItem", back_populates="member_assignments")
    member = relationship("FamilyMember")
    recipe = relationship("Recipe")


class AppSettings(Base):
    __tablename__ = "app_settings"
    id = Column(Integer, primary_key=True)
    key = Column(String(100), unique=True, nullable=False)
    value = Column(Text, nullable=True)


# ─── Family Members ───

class Gender(str, enum.Enum):
    male = "male"
    female = "female"
    other = "other"


class DietModel(str, enum.Enum):
    weight_gain = "weight_gain"
    weight_loss = "weight_loss"
    weight_maintain = "weight_maintain"


member_preferred_recipes = Table(
    "member_preferred_recipes",
    Base.metadata,
    Column("member_id", Integer, ForeignKey("family_members.id", ondelete="CASCADE"), primary_key=True),
    Column("recipe_id", Integer, ForeignKey("recipes.id", ondelete="CASCADE"), primary_key=True),
)

member_disliked_recipes = Table(
    "member_disliked_recipes",
    Base.metadata,
    Column("member_id", Integer, ForeignKey("family_members.id", ondelete="CASCADE"), primary_key=True),
    Column("recipe_id", Integer, ForeignKey("recipes.id", ondelete="CASCADE"), primary_key=True),
)


class FamilyMember(Base):
    __tablename__ = "family_members"
    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False)
    weight = Column(Float, nullable=True)       # кг
    birth_date = Column(Date, nullable=True)
    gender = Column(SAEnum(Gender), nullable=True)
    diet_model = Column(SAEnum(DietModel), nullable=True, default=DietModel.weight_maintain)
    photo_path = Column(String(500), nullable=True)
    color = Column(String(20), nullable=False, default="#FF6B35")
    created_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)

    preferred_recipes = relationship("Recipe", secondary=member_preferred_recipes, lazy="selectin")
    disliked_recipes = relationship("Recipe", secondary=member_disliked_recipes, lazy="selectin")
