"""Introspectable and validated properties defined within a class."""
from enum import Enum


class BaseProperty:
    """Base property descriptor with per-instance configuration."""

    def __init__(
        self,
        *,
        name=None,
        type_=None,
        min_value=None,
        max_value=None,
        on_change=None,
    ):  # pylint: disable=too-many-arguments
        self.name = name
        self.type = type_
        self.min_value = min_value
        self.max_value = max_value
        self.on_change = on_change

    def __set_name__(self, owner, name):
        self.name = name

    def __get__(self, instance, owner):
        if instance is None:
            return self
        return instance._values.get(self.name)

    def _config(self, instance):
        """Return this property's configuration for an instance."""
        return instance._property_config[self.name]  # pylint: disable=protected-access

    def __set__(self, instance, value):
        validated = self.validate(value, instance=instance)
        old_value = instance._values.get(self.name)
        instance._values[self.name] = validated

        callback = self._config(instance)["on_change"]
        if callable(callback) and old_value != validated:
            callback(validated)

    def validate(self, value, *, instance=None):
        """Validate an attempted assignment."""
        if instance is None:
            min_value = self.min_value
            max_value = self.max_value
        else:
            config = self._config(instance)
            min_value = config["min_value"]
            max_value = config["max_value"]

        if self.type and not isinstance(value, self.type):
            raise TypeError(
                f"'{self.name}' must be of type {self.type.__name__}"
            )
        if min_value is not None and value < min_value:
            raise ValueError(f"'{self.name}' must be >= {min_value}")
        if max_value is not None and value > max_value:
            raise ValueError(f"'{self.name}' must be <= {max_value}")
        return value

    def metadata(self, instance=None):
        """Return property metadata, optionally for one instance."""
        if instance is None:
            min_value = self.min_value
            max_value = self.max_value
            on_change = self.on_change
        else:
            config = self._config(instance)
            min_value = config["min_value"]
            max_value = config["max_value"]
            on_change = config["on_change"]

        return {
            "name": self.name,
            "type": self.type.__name__ if self.type else None,
            "min": min_value,
            "max": max_value,
            "on_change": on_change is not None,
        }


class IntProperty(BaseProperty):
    """Integer property."""

    def __init__(self, **kwargs):
        super().__init__(type_=int, **kwargs)

    def validate(self, value, *, instance=None):
        if isinstance(value, bool):
            raise TypeError(f"'{self.name}' must be of type int")
        if isinstance(value, str):
            value = int(value)
        return super().validate(value, instance=instance)


class FloatProperty(BaseProperty):
    """Float property; integer values are converted to float."""

    def __init__(self, **kwargs):
        super().__init__(type_=float, **kwargs)

    def validate(self, value, *, instance=None):
        if isinstance(value, bool):
            raise TypeError(f"'{self.name}' must be of type float")
        if isinstance(value, str):
            value = float(value)
        if isinstance(value, int):
            value = float(value)
        return super().validate(value, instance=instance)


class BoolProperty(BaseProperty):
    """Boolean property."""

    def __init__(self, **kwargs):
        super().__init__(type_=bool, **kwargs)

    def validate(self, value, *, instance=None):
        if isinstance(value, str):
            if value.strip().lower() in ('true', '1', 'yes', 'on'):
                value = True
            elif value.strip().lower() in ('false', '0', 'no', 'off'):
                value = False
        return super().validate(value, instance=instance)


class StringProperty(BaseProperty):
    """String property, optionally restricted to allowed values."""

    def __init__(self, *, allowed_values=None, **kwargs):
        super().__init__(type_=str, **kwargs)
        self.allowed_values = allowed_values

    def validate(self, value, *, instance=None):
        value = super().validate(value, instance=instance)
        if self.allowed_values is not None and value not in self.allowed_values:
            raise ValueError(
                f"'{self.name}' must be one of {self.allowed_values}, got '{value}'"
            )
        return value

    def metadata(self, instance=None):
        meta = super().metadata(instance=instance)
        meta["allowed_values"] = self.allowed_values
        return meta


class EnumProperty(BaseProperty):
    """Enum property; accepts enum members or their names as strings."""

    def __init__(self, enum_type, **kwargs):
        if not isinstance(enum_type, type) or not issubclass(enum_type, Enum):
            raise TypeError("EnumProperty requires an Enum type")
        super().__init__(type_=enum_type, **kwargs)
        self.enum_type = enum_type

    def validate(self, value, *, instance=None):
        if isinstance(value, str):
            matches = [
                    member
                    for member in self.enum_type
                    if member.name.lower().startswith(value.lower())
                    ]
            if value in self.enum_type:
                value = self.enum_type[value]
            elif len(matches) == 1:
                value = matches[0]
            else:
                raise ValueError(
                    f"'{value}' is not a valid name in {self.enum_type.__name__}"
                )
        elif not isinstance(value, self.enum_type):
            raise TypeError(
                f"'{self.name}' must be an instance of {self.enum_type.__name__} "
                "or a name string"
            )

        return super().validate(value, instance=instance)

    def metadata(self, instance=None):
        meta = super().metadata(instance=instance)
        meta["enum"] = [member.name for member in self.enum_type]
        return meta


class PropertyMeta(type):
    """Collect declared properties and forbid overriding inherited properties."""

    def __new__(mcs, name, bases, namespace):
        inherited_props = {}
        for base in bases:
            inherited_props.update(getattr(base, "_declared_properties", {}))

        new_props = {
            key: value
            for key, value in namespace.items()
            if isinstance(value, BaseProperty)
        }

        for key in new_props:
            if key in inherited_props:
                raise TypeError(
                    f"Property '{key}' in class '{name}' overrides inherited "
                    "property from a base class; overriding is not allowed."
                )

        clsobj = super().__new__(mcs, name, bases, namespace)
        clsobj._declared_properties = {**inherited_props, **new_props}
        return clsobj


class PropertyContainer(metaclass=PropertyMeta):  # pylint: disable=no-member
    """Base class for a container of validated, introspectable properties."""

    def __init__(self, **kwargs):
        unknown = set(kwargs) - set(self._declared_properties)
        if unknown:
            unknown_names = ", ".join(sorted(unknown))
            raise AttributeError(
                    f"Unknown propert{'y' if len(unknown) == 1 else 'ies'}: {unknown_names}")

        self._values = {}
        self._property_config = {
            name: {
                "min_value": prop.min_value,
                "max_value": prop.max_value,
                "on_change": prop.on_change,
            }
            for name, prop in self._declared_properties.items()
        }

        for name in self._declared_properties:
            if name in kwargs:
                setattr(self, name, kwargs[name])
            else:
                self._values[name] = None

    def has(self, name):
        """Return whether this container defines a property."""
        return name in self._declared_properties

    def get(self, name):
        """Get a property's value."""
        if name not in self._declared_properties:
            raise AttributeError(f"Unknown property '{name}'")
        return getattr(self, name)

    def validate(self, name, value):
        """Validate a value for a named property without mutating state."""
        if name not in self._declared_properties:
            raise AttributeError(f"Unknown property '{name}'")
        return self._declared_properties[name].validate(value, instance=self)

    def set(self, name, value):
        """Set a property's value, validating it first."""
        if name not in self._declared_properties:
            raise AttributeError(f"Unknown property '{name}'")
        setattr(self, name, value)

    def configure(
        self,
        name,
        *,
        min_value=None,
        max_value=None,
        on_change=None,
        clear_min_value=False,
        clear_max_value=False,
        clear_on_change=False,
    ):  # pylint: disable=too-many-arguments
        """Update per-instance limits and/or callback for a property.

        Pass only the settings to change. The clear_* flags remove existing
        limits or callbacks when set to True.
        """
        if name not in self._declared_properties:
            raise AttributeError(f"Unknown property '{name}'")

        config = self._property_config[name]
        if clear_min_value:
            config["min_value"] = None
        elif min_value is not None:
            config["min_value"] = min_value

        if clear_max_value:
            config["max_value"] = None
        elif max_value is not None:
            config["max_value"] = max_value

        if clear_on_change:
            config["on_change"] = None
        elif on_change is not None:
            if not callable(on_change):
                raise TypeError("on_change must be callable or None")
            config["on_change"] = on_change

    @classmethod
    def class_properties(cls):
        """Return metadata for the class-level property definitions."""
        return [
            prop.metadata()
            for prop in cls._declared_properties.values()
        ]

    def properties(self):
        """Return metadata for this instance's effective configuration."""
        return [
            prop.metadata(instance=self)
            for prop in self._declared_properties.values()
        ]

    def __getitem__(self, key):
        return self.get(key)

    def __setitem__(self, key, value):
        self.set(key, value)


if __name__ == "__main__":
    from pprint import pprint

    class Mode(Enum):
        """Test enum."""
        OFF = 0
        IDLE = 1
        ACTIVE = 2

    class Config(PropertyContainer):
        """Test property container."""
        temperature = FloatProperty(min_value=-273.15)
        count = IntProperty(min_value=0, max_value=100)
        enabled = BoolProperty()
        name = StringProperty(allowed_values=["foo", "bar", "baz"])
        mode = EnumProperty(Mode)

    cfg = Config(
        temperature=25.5,
        count=10,
        enabled=True,
        name="bar",
        mode="ACTIVE",
    )

    print(cfg.mode)
    print(cfg.get("mode"))
    print(cfg["mode"])

    cfg.set("count", 99)
    print(cfg.get("count"))
    cfg["count"] = 88
    print(cfg["count"])

    try:
        cfg["count"] = "abc"
    except TypeError:
        print("Invalid assignment caught.")

    print("\nInstance metadata:")
    pprint(cfg.properties())

    print("\nSubclassing:")
    class SubConfig(Config):
        """Subclass of the container."""
        test = BoolProperty()

    pprint([
        item for item in SubConfig.class_properties()
        if item not in Config.class_properties()
    ])

    print("\nPer-instance configuration:")
    first = Config(count=10)
    second = Config(count=20)
    first.configure("count", min_value=5, max_value=15)
    second.configure("count", min_value=18, max_value=25)
    first.count = 12
    second.count = 22
    print(first.count, second.count)  # 12 22
    try:
        first.count = 16
    except ValueError as exc:
        print(exc)
    print(first.properties()[1])
    print(second.properties()[1])
