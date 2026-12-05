from pathlib import Path
import os

os.chdir(Path(__file__).resolve().parent.parent / "source")

def edit(path, old, new, label):
    p = Path(path)
    s = p.read_text()
    n = s.count(old)
    if n != 1:
        raise RuntimeError(f"{label}: expected exactly one match, found {n} in {path}")
    p.write_text(s.replace(old, new, 1))

# Universe: owner-specific proportional channel scaling, applied after the
# existing LIMIT ceiling and rebuilt from unmodified post-GM values each tick.
edit("engine/src/universe.h",
'''    struct ChannelLimit
    {
        int address;
        int channelCount;
        quint32 value;
    };

    /** Replace all final-output limits owned by $owner in this universe. */''',
'''    struct ChannelLimit
    {
        int address;
        int channelCount;
        quint32 value;
    };

    /** A proportional final-output scale for one DMX channel or 16-bit pair. */
    struct ChannelScale
    {
        int address;
        int channelCount;
        quint32 value;
    };

    /** Replace all final-output limits owned by $owner in this universe. */''',
"Universe ChannelScale struct")

edit("engine/src/universe.h",
'''    void removeChannelLimits(quint32 owner);

    /** Retrieve a modifiable list''',
'''    void removeChannelLimits(quint32 owner);

    /** Replace all proportional channel scales owned by $owner. */
    void setChannelScales(quint32 owner, const QList<ChannelScale> &scales);

    /** Remove all proportional channel scales owned by $owner. */
    void removeChannelScales(quint32 owner);

    /** Retrieve a modifiable list''',
"Universe scale API")

edit("engine/src/universe.h",
'''    QMap<quint32, QList<ChannelLimit>> m_channelLimits;
    /** Addresses limited on the previous tick, restored before reapplying limits. */
    QSet<int> m_limitedAddresses;''',
'''    QMap<quint32, QList<ChannelLimit>> m_channelLimits;
    QMap<quint32, QList<ChannelScale>> m_channelScales;
    /** Addresses controlled on the previous tick, restored before reapplying controls. */
    QSet<int> m_limitedAddresses;''',
"Universe scale storage")

edit("engine/src/universe.cpp",
'''void Universe::removeChannelLimits(quint32 owner)
{
    QMutexLocker locker(&m_channelLimitsMutex);
    m_channelLimits.remove(owner);
}

void Universe::applyChannelLimits()
{
    QList<ChannelLimit> limits;
    {
        QMutexLocker locker(&m_channelLimitsMutex);
        for (auto it = m_channelLimits.constBegin(); it != m_channelLimits.constEnd(); ++it)
            limits.append(it.value());
    }

    QSet<int> currentAddresses;
    for (const ChannelLimit &limit : limits)
    {
        if (limit.address < 0 || limit.address >= m_usedChannels ||
            (limit.channelCount != 1 && limit.channelCount != 2) ||
            limit.address + limit.channelCount > m_usedChannels)
            continue;

        for (int i = 0; i < limit.channelCount; ++i)
            currentAddresses.insert(limit.address + i);
    }

    // Rebuild previously limited output bytes from their un-limited source
    // values first. This also releases a ceiling immediately when its slider
    // is moved, deselected or deleted, including on non-intensity channels.
    for (int address : m_limitedAddresses)
        updatePostGMValue(address);

    for (const ChannelLimit &limit : limits)
    {
        if (limit.address < 0 || limit.address >= m_usedChannels ||
            (limit.channelCount != 1 && limit.channelCount != 2) ||
            limit.address + limit.channelCount > m_usedChannels)
            continue;

        quint32 current = 0;
        for (int i = 0; i < limit.channelCount; ++i)
            current = (current << 8) | uchar(m_postGMValues->at(limit.address + i));

        if (current <= limit.value)
            continue;

        quint32 capped = limit.value;
        for (int i = 0; i < limit.channelCount; ++i)
            (*m_postGMValues)[limit.address + i] = char((capped >> (8 * (limit.channelCount - 1 - i))) & 0xFF);
    }

    m_limitedAddresses = currentAddresses;
}''',
'''void Universe::removeChannelLimits(quint32 owner)
{
    QMutexLocker locker(&m_channelLimitsMutex);
    m_channelLimits.remove(owner);
}

void Universe::setChannelScales(quint32 owner, const QList<ChannelScale> &scales)
{
    QMutexLocker locker(&m_channelLimitsMutex);
    if (scales.isEmpty())
        m_channelScales.remove(owner);
    else
        m_channelScales.insert(owner, scales);
}

void Universe::removeChannelScales(quint32 owner)
{
    QMutexLocker locker(&m_channelLimitsMutex);
    m_channelScales.remove(owner);
}

void Universe::applyChannelLimits()
{
    QList<ChannelLimit> limits;
    QList<ChannelScale> scales;
    {
        QMutexLocker locker(&m_channelLimitsMutex);
        for (auto it = m_channelLimits.constBegin(); it != m_channelLimits.constEnd(); ++it)
            limits.append(it.value());
        for (auto it = m_channelScales.constBegin(); it != m_channelScales.constEnd(); ++it)
            scales.append(it.value());
    }

    QSet<int> currentAddresses;
    for (const ChannelLimit &limit : limits)
    {
        if (limit.address < 0 || limit.address >= m_usedChannels ||
            (limit.channelCount != 1 && limit.channelCount != 2) ||
            limit.address + limit.channelCount > m_usedChannels)
            continue;
        for (int i = 0; i < limit.channelCount; ++i)
            currentAddresses.insert(limit.address + i);
    }
    for (const ChannelScale &scale : scales)
    {
        if (scale.address < 0 || scale.address >= m_usedChannels ||
            (scale.channelCount != 1 && scale.channelCount != 2) ||
            scale.address + scale.channelCount > m_usedChannels)
            continue;
        for (int i = 0; i < scale.channelCount; ++i)
            currentAddresses.insert(scale.address + i);
    }

    // Always rebuild from the unmodified post-GM values. This prevents
    // repeated multiplication on successive timer ticks and releases values
    // immediately when a slider changes selection or is removed.
    for (int address : m_limitedAddresses)
        updatePostGMValue(address);

    // Keep the existing LIMIT behavior: overlapping ceilings use the lowest.
    for (const ChannelLimit &limit : limits)
    {
        if (limit.address < 0 || limit.address >= m_usedChannels ||
            (limit.channelCount != 1 && limit.channelCount != 2) ||
            limit.address + limit.channelCount > m_usedChannels)
            continue;

        quint32 current = 0;
        for (int i = 0; i < limit.channelCount; ++i)
            current = (current << 8) | uchar(m_postGMValues->at(limit.address + i));
        if (current <= limit.value)
            continue;

        for (int i = 0; i < limit.channelCount; ++i)
            (*m_postGMValues)[limit.address + i] =
                char((limit.value >> (8 * (limit.channelCount - 1 - i))) & 0xFF);
    }

    // Each Selective Master is an independent attenuator. If two such sliders
    // intentionally target the same channel, their factors multiply.
    for (const ChannelScale &scale : scales)
    {
        if (scale.address < 0 || scale.address >= m_usedChannels ||
            (scale.channelCount != 1 && scale.channelCount != 2) ||
            scale.address + scale.channelCount > m_usedChannels)
            continue;

        quint32 current = 0;
        for (int i = 0; i < scale.channelCount; ++i)
            current = (current << 8) | uchar(m_postGMValues->at(scale.address + i));

        const quint32 maximum = scale.channelCount == 1 ? 255u : 65535u;
        const double factor = double(qMin(scale.value, maximum)) / double(maximum);
        const quint32 scaled = quint32(qBound(0.0, std::floor(double(current) * factor + 0.5),
                                               double(maximum)));
        for (int i = 0; i < scale.channelCount; ++i)
            (*m_postGMValues)[scale.address + i] =
                char((scaled >> (8 * (scale.channelCount - 1 - i))) & 0xFF);
    }

    m_limitedAddresses = currentAddresses;
}''',
"Universe scale processing")

# VCSlider: dedicated mode, using the existing per-slider channel picker and
# existing Level channel serialization.
edit("qmlui/virtualconsole/vcslider.h",
'enum SliderMode { Level, Adjust, Submaster, GrandMaster, Limit };',
'enum SliderMode { Level, Adjust, Submaster, GrandMaster, Limit, SelectiveMaster };',
"VCSlider enum")

edit("qmlui/virtualconsole/vcslider.h",
'''    /** Remove all output limits owned by this slider. */
    void clearChannelLimits();''',
'''    /** Remove all output controls owned by this slider. */
    void clearChannelLimits();

    /** Write proportional per-channel scales for Selective Master mode. */
    void writeDMXSelectiveMaster(QList<Universe*> universes);''',
"VCSlider selective declaration")

edit("qmlui/virtualconsole/vcslider.cpp",
'''        case Limit: return QString("Limit");
        default: return QString("Unknown");''',
'''        case Limit: return QString("Limit");
        case SelectiveMaster: return QString("SelectiveMaster");
        default: return QString("Unknown");''',
"VCSlider mode to string")

edit("qmlui/virtualconsole/vcslider.cpp",
'''    else if (mode == QString("Limit"))
        return Limit;
    else
        return Adjust;''',
'''    else if (mode == QString("Limit"))
        return Limit;
    else if (mode == QString("SelectiveMaster"))
        return SelectiveMaster;
    else
        return Adjust;''',
"VCSlider string to mode")

edit("qmlui/virtualconsole/vcslider.cpp",
'''    if (m_sliderMode == Limit && mode != Limit)
        clearChannelLimits();''',
'''    if ((m_sliderMode == Limit && mode != Limit) ||
        (m_sliderMode == SelectiveMaster && mode != SelectiveMaster))
        clearChannelLimits();''',
"VCSlider cleanup on mode change")

edit("qmlui/virtualconsole/vcslider.cpp",
'''        case Adjust:
            if (adjust)
                m_adjustChangeCounter++;
        break;''',
'''        case Adjust:
            if (adjust)
                m_adjustChangeCounter++;
        break;
        case Limit:
        case SelectiveMaster:
        break;''',
"VCSlider setValue switch cases")

edit("qmlui/virtualconsole/vcslider.cpp",
'''    Q_ASSERT(mode >= Level && mode <= Limit);''',
'''    Q_ASSERT(mode >= Level && mode <= SelectiveMaster);''',
"VCSlider mode assertion")

edit("qmlui/virtualconsole/vcslider.cpp",
'''        case Limit:
            setAdjustFlashEnabled(false);
            setMonitorEnabled(false);
            setControlledFunction(Function::invalidId());
            setValueDisplayStyle(PercentageValue);
            removeActiveFaders();
            setValue(UCHAR_MAX);
            m_doc->masterTimer()->registerDMXSource(this);
        break;
        case Submaster:''',
'''        case Limit:
        case SelectiveMaster:
            setAdjustFlashEnabled(false);
            setMonitorEnabled(false);
            setControlledFunction(Function::invalidId());
            setValueDisplayStyle(PercentageValue);
            removeActiveFaders();
            setValue(UCHAR_MAX);
            m_doc->masterTimer()->registerDMXSource(this);
        break;
        case Submaster:''',
"VCSlider mode setup")

edit("qmlui/virtualconsole/vcslider.cpp",
'''    if (sliderMode() == Level)
        writeDMXLevel(timer, universes);
    else if (sliderMode() == Adjust)
        writeDMXAdjust(timer, universes);
    else if (sliderMode() == Limit)
        writeDMXLimit(universes);''',
'''    if (sliderMode() == Level)
        writeDMXLevel(timer, universes);
    else if (sliderMode() == Adjust)
        writeDMXAdjust(timer, universes);
    else if (sliderMode() == Limit)
        writeDMXLimit(universes);
    else if (sliderMode() == SelectiveMaster)
        writeDMXSelectiveMaster(universes);''',
"VCSlider DMX dispatch")

edit("qmlui/virtualconsole/vcslider.cpp",
'''        if (universe != nullptr)
            universe->removeChannelLimits(id());''',
'''        if (universe != nullptr)
        {
            universe->removeChannelLimits(id());
            universe->removeChannelScales(id());
        }''',
"VCSlider cleanup")

# Generate the proportional writer from the already-tested channel-address
# resolution logic of LIMIT, changing only the policy and value semantics.
p = Path("qmlui/virtualconsole/vcslider.cpp")
s = p.read_text()
start = s.index("void VCSlider::writeDMXLimit(")
end = s.index("\nvoid VCSlider::writeDMXLevel(", start)
limit_fn = s[start:end]
scale_fn = limit_fn.replace("writeDMXLimit", "writeDMXSelectiveMaster")
scale_fn = scale_fn.replace("QVector<QList<Universe::ChannelLimit>>", "QVector<QList<Universe::ChannelScale>>")
scale_fn = scale_fn.replace("Universe::ChannelLimit limit;", "Universe::ChannelScale scale;")
scale_fn = scale_fn.replace("limit.address", "scale.address")
scale_fn = scale_fn.replace("limit.channelCount", "scale.channelCount")
scale_fn = scale_fn.replace("limit.value", "scale.value")
scale_fn = scale_fn.replace("limit;", "scale;")
scale_fn = scale_fn.replace("append(limit)", "append(scale)")
scale_fn = scale_fn.replace("limits[", "scales[")
scale_fn = scale_fn.replace("limits.size()", "scales.size()")
scale_fn = scale_fn.replace("limits[i]", "scales[i]")
scale_fn = scale_fn.replace("setChannelLimits", "setChannelScales")
scale_fn = scale_fn.replace("ChannelLimit", "ChannelScale")
scale_fn = scale_fn.replace("limits", "scales")
# For 16-bit pairs the slider's 0..255 value is converted to 0..65535;
# the Universe then applies the same rounded proportional factor as 8-bit.
needle = "    m_levelValueChanged = false;\n}"
if scale_fn.count(needle) != 1:
    raise RuntimeError("Could not validate end of generated Selective Master writer")
s = s[:end] + "\n" + scale_fn + s[end:]
p.write_text(s)

# QML: expose the new mode and reuse the exact same selected-channel panel.
edit("qmlui/qml/virtualconsole/VCSliderProperties.qml",
'''                RobotoText
                {
                    height: gridItemsHeight
                    Layout.fillWidth: true
                    label: qsTr("Limit")
                }
              }''',
'''                RobotoText
                {
                    height: gridItemsHeight
                    Layout.fillWidth: true
                    label: qsTr("Limit")
                }

                // row 4: proportional, channel-selective Master
                CustomCheckBox
                {
                    implicitWidth: UISettings.iconSizeMedium
                    implicitHeight: implicitWidth
                    ButtonGroup.group: sliderModeGroup
                    checked: widgetRef ? widgetRef.sliderMode === VCSlider.SelectiveMaster : false
                    onClicked: if (checked && widgetRef) widgetRef.sliderMode = VCSlider.SelectiveMaster
                }

                RobotoText
                {
                    height: gridItemsHeight
                    Layout.fillWidth: true
                    label: qsTr("Selective Master")
                }
              }''',
"QML mode radio")

edit("qmlui/qml/virtualconsole/VCSliderProperties.qml",
'''            visible: widgetRef ? (widgetRef.sliderMode === VCSlider.Level || widgetRef.sliderMode === VCSlider.Limit) : false
            sectionLabel: widgetRef && widgetRef.sliderMode === VCSlider.Limit ? qsTr("Limit mode") : qsTr("Level mode")''',
'''            visible: widgetRef ? (widgetRef.sliderMode === VCSlider.Level ||
                                  widgetRef.sliderMode === VCSlider.Limit ||
                                  widgetRef.sliderMode === VCSlider.SelectiveMaster) : false
            sectionLabel: widgetRef && widgetRef.sliderMode === VCSlider.Limit ? qsTr("Limit mode") :
                          widgetRef && widgetRef.sliderMode === VCSlider.SelectiveMaster ? qsTr("Selective Master channels") :
                          qsTr("Level mode")''',
"QML channel picker visibility")

# In Selective Master mode the channel picker must remain visible, while
# Level-only monitor and Click & Go controls stay hidden (Limit patch already
# gates these on Level).
p = Path("qmlui/qml/virtualconsole/VCSliderProperties.qml")
s = p.read_text()
s = s.replace("widgetRef.sliderMode === VCSlider.Level || widgetRef.sliderMode === VCSlider.Limit",
              "widgetRef.sliderMode === VCSlider.Level || widgetRef.sliderMode === VCSlider.Limit || widgetRef.sliderMode === VCSlider.SelectiveMaster")
p.write_text(s)

print("Selective Master source transformations completed.")
