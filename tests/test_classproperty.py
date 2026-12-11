"""Tests for classproperty."""

from abc import ABC, abstractmethod
import pytest

from tobes_ui.common import classproperty

# Yeah, pylint doesn't have much clue here...
#
# pylint: disable=missing-class-docstring,missing-function-docstring
# pylint: disable=too-few-public-methods,no-self-argument,abstract-class-instantiated
# pylint: disable=pointless-statement,comparison-with-callable


class Foo:
    _value = 42

    @classproperty
    def value(cls):
        return cls._value


class Bar(Foo):
    _value = 100


class Abstract(ABC):
    @classproperty
    @abstractmethod
    def name(cls):
        ...


class Concrete(Abstract):
    @classproperty
    def name(cls):
        return "Concrete"


class TestClassProperty:

    def test_access_through_class(self):
        assert Foo.value == 42

    def test_access_through_instance(self):
        assert Foo().value == 42

    def test_access_uses_actual_subclass(self):
        assert Bar.value == 100
        assert Bar().value == 100

    def test_abstract_class_cannot_be_instantiated(self):
        with pytest.raises(TypeError, match="abstract"):
            Abstract()

    def test_abstract_property_cannot_be_accessed(self):
        with pytest.raises(AttributeError, match="abstract"):
            Abstract.name

    def test_concrete_implementation_is_accessible(self):
        assert Concrete.name == "Concrete"
        assert Concrete().name == "Concrete"

    def test_concrete_implementation_can_be_instantiated(self):
        assert isinstance(Concrete(), Concrete)

    def test_abstract_property_inherited_without_implementation(self):
        class Intermediate(Abstract):
            pass

        with pytest.raises(AttributeError, match="abstract"):
            Intermediate.name

        with pytest.raises(TypeError, match="abstract"):
            Intermediate()

    def test_docstring_is_preserved(self):
        class Documented:
            @classproperty
            def value(cls):
                """My class property."""
                return 42

        assert Documented.__dict__["value"].__doc__ == "My class property."

    def test_abstract_property_survives_multiple_inheritance_levels(self):
        class Intermediate(Abstract):
            pass

        class FurtherIntermediate(Intermediate):
            pass

        assert "name" in FurtherIntermediate.__abstractmethods__

        with pytest.raises(TypeError, match="abstract"):
            FurtherIntermediate()

        with pytest.raises(AttributeError, match="abstract"):
            FurtherIntermediate.name
