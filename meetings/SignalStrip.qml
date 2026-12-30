import QtQuick

Item {
    id: root
    property var samples: []
    property bool review: false
    property bool dark: false
    property real duration: 0
    property real position: 0
    signal seek(real seconds)
    Accessible.role: Accessible.Graphic
    Accessible.name: review ? "Speech activity by chapter" : "Recent audio level"
    Row {
        anchors.fill: parent
        spacing: 2
        Repeater {
            model: root.review ? 80 : 24
            Rectangle {
                required property int index
                property real sample: root.samples[index] || 0
                width: Math.max(1, (root.width+2)/(root.review ? 80 : 24)-2)
                anchors.verticalCenter: parent.verticalCenter
                height: 3 + (root.height-4)*Math.min(1,sample)
                radius: 2
                color: sample >= 0.99 && !root.review ? "#da7651" :
                       sample > 0 ? (root.dark ? "#80d9b4" : "#26836b") :
                       root.dark ? "#536860" : "#c2d2ce"
                Behavior on height { enabled: !root.review; NumberAnimation { duration: 115 } }
            }
        }
    }
    activeFocusOnTab: review
    Keys.onLeftPressed: event => seek(Math.max(0,position-5))
    Keys.onRightPressed: event => seek(Math.min(duration,position+5))
    Rectangle {
        visible: root.review
        width: root.activeFocus ? 4 : 2
        height: parent.height
        color: root.dark ? "#ffc982" : "#bc471c"
        x: Math.max(0,Math.min(parent.width-width,root.position*parent.width/Math.max(1,root.duration)))
    }
    MouseArea {
        anchors.fill: parent
        enabled: root.review && root.duration > 0
        cursorShape: Qt.PointingHandCursor
        onClicked: mouse => root.seek(root.duration * mouse.x / width)
    }
}
