import QtQuick
import QtQuick.Controls

Rectangle {
    id: root
    property bool dark
    property int playing: -1
    property int total: 0
    property int current: list.currentIndex
    property color ink: dark ? "#ecf3ef" : "#1c2927"
    color: dark ? "#151d1c" : "#ffffff"
    signal seek(real seconds)
    signal correct()
    signal frame(int number)
    signal manualScroll()
    function reveal(i) {
        list.currentIndex = i
        list.positionViewAtIndex(i, ListView.Contain)
    }
    function refresh() {
        list.model = null
        playing = -1
        list.model = total
        list.positionViewAtBeginning()
    }
    ListView {
        id: list
        anchors.fill: parent
        clip: true
        cacheBuffer: 350
        onMovementStarted: root.manualScroll()
        ScrollBar.vertical: ScrollBar {
            onPressedChanged: if (pressed) root.manualScroll()
        }
        delegate: Rectangle {
            id: block
            required property int index
            width: list.width - 16
            height: group.height + 20
            radius: 8
            color: root.playing === index ? (root.dark ? "#203f36" : "#e5f3ed") : root.color
            Column {
                id: group
                x: 10
                y: 10
                width: parent.width - 20
                Repeater {
                    model: sourceRows ? sourceRows.entry(block.index) : []
                    Column {
                        id: turn
                        required property var modelData
                        width: group.width
                        Row {
                            spacing: 8
                            Button {
                                flat: true
                                contentItem: Text { text: turn.modelData.stamp; color: root.ink; font.pixelSize: 14 }
                                Accessible.name: "Go to " + turn.modelData.stamp
                                onClicked: root.seek(turn.modelData.seconds)
                            }
                            Rectangle {
                                width: 9
                                height: 9
                                radius: 5
                                anchors.verticalCenter: parent.verticalCenter
                                color: turn.modelData.dot
                            }
                            Button {
                                flat: true
                                property string label: turn.modelData.image >= 0 ? "Open screen" : turn.modelData.speaker
                                contentItem: Text { text: parent.label; textFormat: Text.PlainText; color: root.ink; font.bold: true; font.pixelSize: 14 }
                                Accessible.name: label
                                onClicked: turn.modelData.image >= 0 ? root.frame(turn.modelData.image) : root.correct()
                            }
                        }
                        TextEdit {
                            text: turn.modelData.body
                            width: parent.width
                            readOnly: true
                            selectByMouse: true
                            wrapMode: TextEdit.Wrap
                            font.pixelSize: 16
                            textFormat: TextEdit.PlainText
                            color: root.ink
                        }
                    }
                }
            }
        }
    }
}
